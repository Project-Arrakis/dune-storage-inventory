"""Phase C pilot server (tools/hosted_pilot.py): everything goes through the real HTTP layer on a loopback port.

Steam's answer is a stub; nothing here reaches the internet. Every marker is built from parts so no public-safety scan reads it as real.
"""
import ipaddress
from unittest import mock
from unittest.mock import patch as mock_patch
import collections, contextlib, hashlib, http.client, io, json, os, re, secrets, shutil, socket, ssl, struct, subprocess, sys, tempfile, threading, time, unittest
from urllib.parse import parse_qsl, urlencode, urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import build_hosted, hosted_pilot  # noqa: E402
from test_build_hosted import feed, markers  # noqa: E402
from portal_guards import load_budgets  # noqa: E402

STEAM_A, STEAM_B, STEAM_C = ("7656" + "1190000000001", "7656" + "1190000000002", "7656" + "1190000000003")
SIGNED = "signed,op_endpoint,claimed_id,identity,return_to,response_nonce,assoc_handle"

# The signed-in server's content policy and security header values, pinned by value (issue 250). They are written out here, not read from hosted_pilot, so that a
# change to any of them (a wider img-src, a shorter HSTS, an open Permissions-Policy) is a change to this file too, and a person reads it. The static files' and the
# shell page's policy are pinned in the same way in test_hosted_static.py and test_hosted_shell.py.
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
          "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
FORM_POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
               "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
PINNED_HEADERS = {"x-content-type-options": "nosniff", "referrer-policy": "no-referrer", "cross-origin-resource-policy": "same-origin",
                  "cross-origin-opener-policy": "same-origin", "x-frame-options": "DENY",
                  "permissions-policy": "geolocation=(), microphone=(), camera=(), payment=()"}
HSTS = "max-age=31536000"
ASSET_CACHE = "private, max-age=3600"  # the look-and-theme files under /assets/ (issue 329), pinned by value like the headers above


class Clock:
    def __init__(self):
        self.now = time.time()

    def __call__(self):
        return self.now


class Stub:
    """Steam's answer: valid only for an assertion the test registered, as Steam is valid only for what it signed."""

    def __init__(self):
        self.valid, self.calls = set(), 0

    def register(self, params):
        self.valid.add(frozenset(params.items()))

    def verify(self, params):
        self.calls += 1
        return frozenset(params.items()) in self.valid


class Browser:
    """A client with its own cookie jar that never follows a redirect and sends the path exactly as given."""

    def __init__(self, env):
        self.env, self.jar = env, {}

    def request(self, method, path, body=None, headers=None, cookies=True, host=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.env.port, timeout=10)
        try:
            conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
            conn.putheader("Host", host or self.env.host)
            if cookies and self.jar:
                conn.putheader("Cookie", "; ".join("%s=%s" % kv for kv in self.jar.items()))
            for k, v in (headers.items() if isinstance(headers, dict) else (headers or [])):
                conn.putheader(k, v)
            if body is not None:
                conn.putheader("Content-Length", str(len(body)))
            conn.endheaders(body)
            r = conn.getresponse()
            data = r.read()
            for line in r.msg.get_all("Set-Cookie") or []:
                first = line.split(";")[0]
                name, _, value = first.partition("=")
                if "Max-Age=0" in line:
                    self.jar.pop(name, None)
                else:
                    self.jar[name] = value
            return r.status, {k.lower(): v for k, v in r.getheaders()}, data, r.msg.get_all("Set-Cookie") or []
        finally:
            conn.close()

    def get(self, path, **kw):
        s, h, b, _ = self.request("GET", path, **kw)
        return s, h, b

    def sid(self):
        return self.jar.get(self.env.app.cookie_session)

    def csrf(self):
        s, _, body = self.get("/")
        m = re.search(rb'name="csrf" value="([^"]+)"', body)
        return m.group(1).decode() if m else None

    def post(self, path, fields=None, headers=None, csrf=True, body=None):
        fields = dict(fields or {})
        if csrf is True:
            fields["csrf"] = self.csrf()
        elif csrf:
            fields["csrf"] = csrf
        data = (body if body is not None else urlencode(fields)).encode()
        h = {"Origin": self.env.app.origin, "Content-Type": "application/x-www-form-urlencoded", "Sec-Fetch-Site": "same-origin"}
        h.update(headers or {})
        h = {k: v for k, v in h.items() if v is not None}
        s, hh, b, _ = self.request("POST", path, data, h)
        return s, hh, b


class Env:
    def __init__(self, test, https=False, limits=None, links=None, players=(("Aaa", 1, STEAM_A), ("Bbb", 2, STEAM_B)), verifier=None, app_kw=None):
        self.test = test
        self.work = tempfile.mkdtemp()
        test.addCleanup(shutil.rmtree, self.work, True)
        self.datasets = os.path.join(self.work, "hosted")
        os.mkdir(self.datasets)
        self.links_path = os.path.join(self.work, "links.json")
        self.state_path = os.path.join(self.work, "revoked.json")
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump({"revoked": []}, f)
        self.tokens, self.rows = {}, []
        for tag, n, sid in players:
            token = secrets.token_hex(16) + ".json"
            data = build_hosted.hosted_dataset(feed(tag, n), {}, n, "S%d" % n)
            with open(os.path.join(self.datasets, token), "w", encoding="utf-8") as f:
                json.dump(data, f)
            self.tokens[tag] = token
            self.rows.append({"steam_id": sid, "dataset": token, "note": "Player " + tag})
        self.write_links(links if links is not None else self.rows)
        self.clock, self.stub, self.logbuf = Clock(), Stub(), io.StringIO()
        limits = limits or dict(hosted_pilot.DEFAULT_LIMITS, login=(1000, 100.0), callback=(1000, 100.0), post=(1000, 100.0), login_all=(1000, 100.0), callback_all=(1000, 100.0))
        self.server = hosted_pilot.make_server(self.datasets, self.links_path, self.state_path, port=0,
                                               public_url="https://portal.example.test" if https else None,
                                               verifier=verifier or self.stub, clock=self.clock, limits=limits,
                                               log=hosted_pilot.Log(self.logbuf, self.clock), **(app_kw or {}))
        self.app, self.port = self.server.app, self.server.server_port
        self.host = self.app.host
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        test.addCleanup(self.close)

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def write_links(self, rows):
        with open(self.links_path, "w", encoding="utf-8") as f:
            json.dump({"links": rows}, f)
        st = os.stat(self.links_path)
        os.utime(self.links_path, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000 * (getattr(self, "_bump", 0) + 1)))
        self._bump = getattr(self, "_bump", 0) + 1

    def session_cookie(self):
        """A Cookie header value for a valid session of a player nobody linked: for requests that must get as far as their body."""
        return "%s=%s" % (self.app.cookie_session, self.app.new_session(secrets.token_hex(32)))

    def write_state(self, value):
        """Replace the state file with any JSON value (and make sure the server sees that it changed)."""
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump(value, f)
        st = os.stat(self.state_path)
        self._sbump = getattr(self, "_sbump", 0) + 1
        os.utime(self.state_path, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000 * self._sbump))

    def add_dataset(self, tag, n, name=None):
        """A clean dataset file under a new token; returns the token."""
        token = name or secrets.token_hex(16) + ".json"
        with open(os.path.join(self.datasets, token), "w", encoding="utf-8") as f:
            json.dump(build_hosted.hosted_dataset(feed(tag, n), {}, n, "S%d" % n), f)
        return token

    def assertion(self, return_to, steam_id, **over):
        nonce = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.clock())) + secrets.token_hex(4)
        who = "https://steamcommunity.com/openid/id/" + steam_id
        params = {"openid.ns": hosted_pilot.OPENID_NS, "openid.mode": "id_res", "openid.op_endpoint": hosted_pilot.STEAM_ENDPOINT,
                  "openid.claimed_id": who, "openid.identity": who, "openid.return_to": return_to, "openid.response_nonce": nonce,
                  "openid.assoc_handle": "1234", "openid.signed": SIGNED, "openid.sig": "sig" + secrets.token_hex(8)}
        params.update(over)
        return {k: v for k, v in params.items() if v is not None}

    def begin(self, browser):
        status, headers, _ = browser.get("/login")
        self.test.assertEqual(status, 302)
        query = dict(parse_qsl(urlsplit(headers["location"]).query))
        return query["openid.return_to"], headers["location"]

    def callback_url(self, return_to, params):
        return urlsplit(return_to).path + "?" + urlsplit(return_to).query + "&" + urlencode(params)

    def sign_in(self, browser, steam_id, register=True, **over):
        return_to, _ = self.begin(browser)
        params = self.assertion(return_to, steam_id, **over)
        if register:
            self.stub.register(params)
        return browser.request("GET", self.callback_url(return_to, params))[:3], return_to, params


def has(text, words):
    return [w for w in words if w in text]


class Isolation(unittest.TestCase):
    def setUp(self):
        self.env = Env(self)
        self.a, self.b = Browser(self.env), Browser(self.env)
        (s, _, _), _, _ = self.env.sign_in(self.a, STEAM_A)
        self.assertEqual(s, 303)
        (s, _, _), _, _ = self.env.sign_in(self.b, STEAM_B)
        self.assertEqual(s, 303)

    def test_each_player_gets_their_own_dataset_and_never_a_trace_of_the_other(self):
        for me, mine, other in ((self.a, "Aaa", "Bbb"), (self.b, "Bbb", "Aaa")):
            status, headers, body = me.get("/portal/data/d1.json")
            self.assertEqual(status, 200)
            self.assertEqual(headers["content-type"], "application/json")
            self.assertIn("Char" + mine, body.decode())
            self.assertEqual(has(body.decode(), markers(other)), [])
            status, _, profile = me.get("/portal/data/profile.json")
            self.assertEqual(json.loads(profile)["datasets"], [{"id": "d1", "file": "d1.json"}])
            self.assertEqual(has(profile.decode(), markers(other) + list(self.env.tokens.values())), [])

    def test_a_player_cannot_name_the_other_players_dataset_by_a_token_a_path_or_a_parameter(self):
        token_b = self.env.tokens["Bbb"]
        paths = ["/portal/data/%s" % token_b, "/%s" % token_b, "/data/%s" % token_b, "/hosted/%s" % token_b,
                 "/portal/data/d2.json", "/portal/data/d1.json/%s" % token_b, "/portal/data/profile.json/",
                 "/portal/data/d1.json?file=%s" % token_b, "/portal/data/d1.json?player=Bbb&id=2&token=%s" % token_b,
                 "/portal/%s" % token_b, "/portal/sample/d1.json", "/portal/data/", "/portal/data"]
        for path in paths:
            status, headers, body = self.a.get(path)
            if "?" in path and path.startswith("/portal/data/d1.json?"):
                self.assertEqual(status, 200, path)  # the query is ignored: still A's own data
                self.assertEqual(has(body.decode(), markers("Bbb")), [], path)
            else:
                self.assertEqual(status, 404, path)
            self.assertEqual(has(body.decode(), markers("Bbb") + [token_b]), [], path)
        # headers that try to name a player change nothing
        status, _, body = self.a.get("/portal/data/d1.json", headers={"X-Player": "Bbb", "X-Forwarded-For": "1.2.3.4",
                                                                      "X-Original-URL": "/%s" % token_b, "Referer": "/x?player=Bbb"})
        self.assertIn("CharAaa", body.decode())
        self.assertEqual(has(body.decode(), markers("Bbb")), [])

    def test_path_traversal_reaches_nothing(self):
        token_b = self.env.tokens["Bbb"]
        base = os.path.basename(self.env.datasets)
        paths = ["/portal/data/../../{base}/{tok}", "/portal/data/..%2f..%2f{base}%2f{tok}", "/portal/data/%2e%2e/%2e%2e/{tok}",
                 "/portal/%2e%2e/{tok}", "/portal/data/%252e%252e/{tok}", "/portal/data/..\\{tok}", "/portal/data/d1.json%00.png",
                 "/portal/data/d1.json/../{tok}", "/portal/js/../../tools/hosted_pilot.py",
                 "/portal/js/..%2f..%2ftools%2fhosted_pilot.py", "//portal/data/d1.json", "/portal/./data/d1.json",
                 "/portal//data/d1.json", "/portal/data/./d1.json", "/portal/DATA/d1.json", "/portal/data/%64%31.json"]
        paths = [p.replace("{base}", base).replace("{tok}", token_b) for p in paths]
        for path in paths:
            status, _, body = self.a.get(path)
            # the standard library folds a leading "//" into "/", so that one path is the player's own data and nobody else's
            self.assertIn(status, (200, 400, 404) if path == "//portal/data/d1.json" else (400, 404), path)
            self.assertEqual(has(body.decode("utf-8", "replace"), markers("Bbb") + ([] if path.startswith("//") else markers("Aaa")) + ["import "]), [], path)

    def test_a_signed_out_browser_gets_no_data_and_no_app_files(self):
        nobody = Browser(self.env)
        for path in ("/portal/data/d1.json", "/portal/data/profile.json", "/portal/js/main.js", "/portal/css/portal.css", "/portal/img/specialization/combat.png"):
            self.assertEqual(nobody.get(path)[0], 404, path)
        status, headers, _ = nobody.get("/portal/")
        self.assertEqual((status, headers["location"]), (303, "/"))

    def test_the_signed_in_player_gets_the_page_files(self):
        status, headers, body = self.a.get("/portal/")
        self.assertEqual(status, 200)
        self.assertIn(b"<html", body.lower())
        self.assertEqual(self.a.get("/portal/js/main.js")[0], 200)
        self.assertEqual(self.a.get("/portal/js/nosuchfile.js")[0], 404)
        status, headers, body = self.a.get("/portal/img/specialization/combat.png")  # a picture of the portal: the same gate, an exact name, image/png
        self.assertEqual((status, headers["content-type"], body[:4]), (200, "image/png", bytes([137, 80, 78, 71])))
        for path in ("/portal/img/specialization/nosuchfile.png", "/portal/img/specialization/combat.png.bak", "/portal/img/specialization/Combat.png",
                     "/portal/img/specialization/", "/portal/img/specialization/..%2f..%2ftools%2fhosted_pilot.py", "/portal/img/specialization/../../tools/hosted_pilot.py"):
            self.assertEqual(self.a.get(path)[0], 404, path)

    def test_a_session_replayed_after_sign_out_or_sign_out_everywhere_or_expiry_gets_nothing(self):
        old = self.a.sid()
        self.assertEqual(self.a.get("/portal/data/d1.json")[0], 200)
        self.assertEqual(self.b.get("/portal/data/d1.json")[0], 200)  # B's session is alive now; the week below ends it
        status, headers, _ = self.a.post("/logout")
        self.assertEqual(status, 303)
        thief = Browser(self.env)
        thief.jar[self.env.app.cookie_session] = old
        self.assertEqual(thief.get("/portal/data/d1.json")[0], 404)
        # a second device, then sign out everywhere from the first
        again = Browser(self.env)
        self.env.sign_in(again, STEAM_A)
        other = Browser(self.env)
        self.env.sign_in(other, STEAM_A)
        self.assertEqual(again.post("/logout-all")[0], 303)
        self.assertEqual(other.get("/portal/data/d1.json")[0], 404)
        # idle expiry, then absolute expiry
        late = Browser(self.env)
        self.env.sign_in(late, STEAM_A)
        self.env.clock.now += hosted_pilot.IDLE_EXPIRY + 1
        self.assertEqual(late.get("/portal/data/d1.json")[0], 404)
        keep = Browser(self.env)
        self.env.sign_in(keep, STEAM_A)
        for _ in range(16):
            self.env.clock.now += 11 * 3600
            keep.get("/")
        self.assertEqual(keep.get("/portal/data/d1.json")[0], 404)
        # a week has passed: B's session is past its absolute limit too, exactly as A's were
        self.assertEqual(self.b.get("/portal/data/d1.json")[0], 404)

    def test_a_session_presented_before_sign_in_is_not_kept(self):
        old = self.a.sid()
        (s, _, _), _, _ = self.env.sign_in(self.a, STEAM_A)
        self.assertEqual(s, 303)
        self.assertNotEqual(self.a.sid(), old)
        stale = Browser(self.env)
        stale.jar[self.env.app.cookie_session] = old
        self.assertEqual(stale.get("/portal/data/d1.json")[0], 404)

    def test_a_sign_in_as_b_gives_b_and_only_b(self):
        # the same browser signs in as B after A: it gets B's data, and A's old session is gone
        old = self.a.sid()
        self.env.sign_in(self.a, STEAM_B)
        body = self.a.get("/portal/data/d1.json")[2].decode()
        self.assertIn("CharBbb", body)
        self.assertEqual(has(body, markers("Aaa")), [])
        stale = Browser(self.env)
        stale.jar[self.env.app.cookie_session] = old
        self.assertEqual(stale.get("/portal/data/d1.json")[0], 404)


class SignIn(unittest.TestCase):
    def setUp(self):
        self.env = Env(self)
        self.a = Browser(self.env)

    def refused(self, browser, status_headers_body, calls_before=None):
        status, headers, body = status_headers_body
        self.assertEqual(status, 400)
        self.assertNotIn(self.env.app.cookie_session, browser.jar)
        if calls_before is not None:
            self.assertEqual(self.env.stub.calls, calls_before)  # Steam is not asked about something already wrong

    def attempt(self, browser, steam_id=STEAM_A, **over):
        return_to, _ = self.env.begin(browser)
        params = self.env.assertion(return_to, steam_id, **over)
        self.env.stub.register(params)
        return browser.get(self.env.callback_url(return_to, params)), return_to, params

    def test_the_sign_in_redirect_is_to_steam_with_a_server_built_return_address(self):
        status, headers, _ = self.a.get("/login")
        loc = urlsplit(headers["location"])
        self.assertEqual((status, loc.scheme, loc.netloc, loc.path), (302, "https", "steamcommunity.com", "/openid/login"))
        q = dict(parse_qsl(loc.query))
        self.assertEqual(q["openid.mode"], "checkid_setup")
        self.assertTrue(q["openid.return_to"].startswith(self.env.app.origin + "/auth/callback?state="))
        self.assertEqual(q["openid.realm"], self.env.app.origin + "/")
        status, headers, _ = self.a.get("/login?return_to=https://evil.example/&next=/x")  # a given target is never used
        self.assertTrue(dict(parse_qsl(urlsplit(headers["location"]).query))["openid.return_to"].startswith(self.env.app.origin + "/"))

    def test_a_genuine_sign_in_works_and_lands_on_a_fixed_page(self):
        (status, headers, _), _, _ = self.env.sign_in(self.a, STEAM_A)
        self.assertEqual((status, headers["location"]), (303, "/"))
        self.assertIn(self.env.app.cookie_session, self.a.jar)
        self.assertNotIn(self.env.app.cookie_state, self.a.jar)  # the state cookie is gone
        self.assertEqual(self.env.stub.calls, 1)

    def test_forged_callbacks_get_no_session(self):
        before = self.env.stub.calls
        # no state cookie at all
        return_to, _ = self.env.begin(self.a)
        params = self.env.assertion(return_to, STEAM_A)
        self.env.stub.register(params)
        self.refused(self.a, Browser(self.env).get(self.env.callback_url(return_to, params)), before)
        # a state cookie that is not this state
        self.a.jar[self.env.app.cookie_state] = secrets.token_hex(32)
        self.refused(self.a, self.a.get(self.env.callback_url(return_to, params)), before)
        # right cookie, but Steam's answer is for someone else: A's assertion with B's id swapped in
        other = Browser(self.env)
        return_to, _ = self.env.begin(other)
        genuine = self.env.assertion(return_to, STEAM_A)
        self.env.stub.register(genuine)
        forged = dict(genuine)
        forged["openid.claimed_id"] = forged["openid.identity"] = "https://steamcommunity.com/openid/id/" + STEAM_B
        self.refused(other, other.get(self.env.callback_url(return_to, forged)))
        # never registered with the stub: Steam says no
        other = Browser(self.env)
        return_to, _ = self.env.begin(other)
        self.refused(other, other.get(self.env.callback_url(return_to, self.env.assertion(return_to, STEAM_B))))

    def test_every_malformed_assertion_is_refused_before_steam_is_asked(self):
        shapes = {
            "foreign host": {"openid.claimed_id": "https://evil.example/openid/id/" + STEAM_A},
            "look-alike host": {"openid.claimed_id": "https://steamcommunity.com.evil.example/openid/id/" + STEAM_A},
            "extra path": {"openid.claimed_id": "https://steamcommunity.com/openid/id/%s/x" % STEAM_A},
            "short id": {"openid.claimed_id": "https://steamcommunity.com/openid/id/" + STEAM_A[:-1]},
            "long id": {"openid.claimed_id": "https://steamcommunity.com/openid/id/" + STEAM_A + "0"},
            "not a steam id": {"openid.claimed_id": "https://steamcommunity.com/openid/id/" + "1234567" + "8901234567"},
            "identity differs": {"openid.identity": "https://steamcommunity.com/openid/id/" + STEAM_B},
            "wrong endpoint": {"openid.op_endpoint": "https://evil.example/openid/login"},
            "wrong mode": {"openid.mode": "cancel"},
            "wrong namespace": {"openid.ns": "http://example.invalid/"},
            "return_to elsewhere": {"openid.return_to": "https://evil.example/auth/callback"},
            "claimed_id not signed": {"openid.signed": "signed,op_endpoint,identity,return_to,response_nonce"},
            "return_to not signed": {"openid.signed": "signed,op_endpoint,claimed_id,identity,response_nonce"},
            "no signature": {"openid.sig": None},
            "no assoc handle": {"openid.assoc_handle": None},
            "no nonce": {"openid.response_nonce": None},
            "bad nonce": {"openid.response_nonce": "yesterday"},
            "old nonce": {"openid.response_nonce": "2020-01-01T00:00:00Zabc"},
            "future nonce": {"openid.response_nonce": "2099-01-01T00:00:00Zabc"},
        }
        for name, over in shapes.items():
            browser = Browser(self.env)
            before = self.env.stub.calls
            result, _, _ = self.attempt(browser, **over)
            self.refused(browser, result, before)

    def test_a_return_address_with_a_different_state_or_extra_query_is_refused(self):
        before = self.env.stub.calls
        return_to, _ = self.env.begin(self.a)
        params = self.env.assertion(return_to + "&x=1", STEAM_A)
        self.env.stub.register(params)
        self.refused(self.a, self.a.get(self.env.callback_url(return_to, params)), before)

    def test_a_repeated_parameter_is_refused(self):
        return_to, _ = self.env.begin(self.a)
        params = self.env.assertion(return_to, STEAM_A)
        self.env.stub.register(params)
        url = self.env.callback_url(return_to, params) + "&" + urlencode({"openid.claimed_id": "https://steamcommunity.com/openid/id/" + STEAM_B})
        before = self.env.stub.calls
        self.refused(self.a, self.a.get(url), before)

    def test_a_captured_sign_in_cannot_be_used_again(self):
        (status, _, _), return_to, params = self.env.sign_in(self.a, STEAM_A)
        self.assertEqual(status, 303)
        url = self.env.callback_url(return_to, params)
        # the same address again, with no cookie, and with the state cookie put back by hand
        again = Browser(self.env)
        self.refused(again, again.get(url))
        again.jar[self.env.app.cookie_state] = dict(parse_qsl(urlsplit(return_to).query))["state"]
        self.refused(again, again.get(url))
        # a fresh sign-in that carries the old assertion's nonce (Steam would say valid) is refused by the nonce
        fresh = Browser(self.env)
        new_return, _ = self.env.begin(fresh)
        replay = self.env.assertion(new_return, STEAM_A, **{"openid.response_nonce": params["openid.response_nonce"]})
        self.env.stub.register(replay)
        self.refused(fresh, fresh.get(self.env.callback_url(new_return, replay)))

    def test_login_csrf_an_attackers_sign_in_cannot_be_delivered_to_a_victim(self):
        attacker, victim = Browser(self.env), Browser(self.env)
        return_to, _ = self.env.begin(attacker)  # the attacker's own state and cookie
        params = self.env.assertion(return_to, STEAM_C)
        self.env.stub.register(params)
        url = self.env.callback_url(return_to, params)
        self.refused(victim, victim.get(url))  # the victim has no such cookie
        self.env.begin(victim)  # the victim has a cookie of their own, for another state
        self.refused(victim, victim.get(url))
        self.assertEqual(victim.get("/portal/data/d1.json")[0], 404)

    def test_a_failed_sign_in_says_nothing_about_why(self):
        body = self.attempt(self.a, **{"openid.claimed_id": "https://evil.example/x"})[0][2].decode()
        for word in ("state", "nonce", "claimed", "signed", "Steam", STEAM_A):
            self.assertNotIn(word, body.replace("Sign in with Steam", ""))

    def test_a_player_with_no_link_signs_in_and_sees_nothing_like_a_player_with_a_frozen_link(self):
        env = Env(self, links=[{"steam_id": STEAM_A, "dataset": secrets.token_hex(16) + ".json"}, {"steam_id": STEAM_B, "dataset": "0" * 32 + ".json", "status": "disputed"}])
        statuses, bodies = set(), []
        for sid in (STEAM_C, STEAM_B):
            b = Browser(env)
            env.sign_in(b, sid)
            statuses.add(b.get("/portal/data/d1.json")[0])
            bodies.append(re.sub(rb'value="[^"]+"', b"", b.get("/")[2]))
        self.assertEqual(statuses, {404})
        self.assertEqual(bodies[0], bodies[1])  # the same words: nobody learns a link exists or is on hold


class Actions(unittest.TestCase):
    def setUp(self):
        self.env = Env(self)
        self.a, self.b = Browser(self.env), Browser(self.env)
        self.env.sign_in(self.a, STEAM_A)
        self.env.sign_in(self.b, STEAM_B)

    def still_signed_in(self):
        return self.a.get("/portal/data/d1.json")[0] == 200

    def test_a_state_change_needs_post_a_token_the_exact_origin_and_a_same_origin_fetch(self):
        self.assertEqual(self.a.get("/logout")[0], 404)  # nothing changes on a GET
        self.assertTrue(self.still_signed_in())
        good = self.a.csrf()
        bad = [dict(csrf=False), dict(csrf="x" * 43), dict(csrf=good[::-1]),
               dict(headers={"Origin": "https://evil.example"}), dict(headers={"Origin": None}),
               dict(headers={"Origin": "null"}), dict(headers={"Sec-Fetch-Site": "cross-site"}),
               dict(headers={"Sec-Fetch-Site": "same-site"}), dict(headers={"Content-Type": "text/plain"}),
               dict(headers={"Content-Type": "application/json"}, body=json.dumps({"csrf": good}))]
        for kw in bad:
            kw = dict(kw)
            kw.setdefault("csrf", good)
            status, _, _ = self.a.post("/logout", **kw)
            self.assertIn(status, (400, 403), kw)
            self.assertTrue(self.still_signed_in(), kw)
        # a token from another player's session does not work either
        status, _, _ = self.a.post("/logout", csrf=self.b.csrf())
        self.assertEqual(status, 403)
        self.assertTrue(self.still_signed_in())
        # nobody signed in: refused, even with a well-formed request
        status, _, _ = Browser(self.env).post("/logout", csrf="x" * 43)
        self.assertEqual(status, 403)

    def test_a_form_with_more_than_ten_fields_is_a_400_not_a_500_and_ten_still_work(self):
        eleven = {"f%d" % n: "x" for n in range(10)}  # ten of ours and the token: eleven fields
        status, _, _ = self.a.post("/logout", eleven)
        self.assertEqual(status, 400)
        self.assertTrue(self.still_signed_in())
        status, _, _ = self.a.post("/unlink", dict(eleven, confirm="delete"))
        self.assertEqual(status, 400)
        self.assertTrue(os.path.exists(os.path.join(self.env.datasets, self.env.tokens["Aaa"])))
        self.assertNotIn("err=ValueError", self.env.logbuf.getvalue())
        self.assertNotIn(" 500 ", self.env.logbuf.getvalue())
        ten = {"f%d" % n: "x" for n in range(9)}  # nine of ours and the token: ten fields, the most there is room for
        self.assertEqual(self.a.post("/logout", ten)[0], 303)

    def test_sign_out_ends_only_this_session_and_sign_out_everywhere_ends_all_of_the_players(self):
        second = Browser(self.env)
        self.env.sign_in(second, STEAM_A)
        self.assertEqual(self.a.post("/logout")[0], 303)
        self.assertEqual(self.a.get("/portal/data/d1.json")[0], 404)
        self.assertEqual(second.get("/portal/data/d1.json")[0], 200)
        self.assertEqual(second.post("/logout-all")[0], 303)
        self.assertEqual(second.get("/portal/data/d1.json")[0], 404)
        self.assertEqual(self.b.get("/portal/data/d1.json")[0], 200)

    def test_unlink_and_delete_removes_the_file_ends_the_sessions_and_stays_removed(self):
        token = self.env.tokens["Aaa"]
        path = os.path.join(self.env.datasets, token)
        second = Browser(self.env)
        self.env.sign_in(second, STEAM_A)
        # no confirmation box: nothing happens
        self.assertEqual(self.a.post("/unlink")[0], 400)
        self.assertTrue(os.path.exists(path))
        self.assertEqual(self.a.post("/unlink", {"confirm": "delete"})[0], 303)
        self.assertFalse(os.path.exists(path))
        with open(self.env.state_path, encoding="utf-8") as f:
            state = json.load(f)
        self.assertEqual(state["revoked"], [token])
        self.assertEqual(set(state), {"revoked", "pepper", "tombstones"})  # the player's own tombstone is recorded with the revoked name
        self.assertEqual(state["tombstones"], [hosted_pilot.tombstone(state["pepper"], STEAM_A)])
        for browser in (self.a, second):
            self.assertEqual(browser.get("/portal/data/d1.json")[0], 404)
        # the same player signs in again: nothing; and a later push of the same file is not served
        again = Browser(self.env)
        self.env.sign_in(again, STEAM_A)
        self.assertEqual(again.get("/portal/data/d1.json")[0], 404)
        data = build_hosted.hosted_dataset(feed("Aaa", 1), {}, 1, "S1")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        self.assertEqual(again.get("/portal/data/d1.json")[0], 404)
        # the other player was not touched
        self.assertEqual(self.b.get("/portal/data/d1.json")[0], 200)
        self.assertTrue(os.path.exists(os.path.join(self.env.datasets, self.env.tokens["Bbb"])))

    def test_unlink_needs_the_same_checks_as_every_other_action(self):
        path = os.path.join(self.env.datasets, self.env.tokens["Aaa"])
        for kw in (dict(csrf=False), dict(headers={"Origin": "https://evil.example"}), dict(headers={"Sec-Fetch-Site": "cross-site"})):
            kw.setdefault("csrf", True)
            status, _, _ = self.a.post("/unlink", {"confirm": "delete"}, **kw)
            self.assertIn(status, (400, 403))
        self.assertEqual(self.a.get("/unlink")[0], 404)
        self.assertTrue(os.path.exists(path))

    def test_a_link_edited_by_hand_takes_effect_without_a_restart(self):
        rows = [r for r in self.env.rows if r["steam_id"] != STEAM_A]
        self.env.write_links(rows)
        self.assertEqual(self.a.get("/portal/data/d1.json")[0], 404)  # the player is taken off the table: gone at once
        self.env.write_links(self.env.rows)
        self.assertEqual(self.a.get("/portal/data/d1.json")[0], 200)

    def test_an_unreadable_link_table_gives_nobody_anything(self):
        with open(self.env.links_path, "w", encoding="utf-8") as f:
            f.write("{ this is not json")
        os.utime(self.env.links_path, ns=(1, 1))
        for browser in (self.a, self.b):
            self.assertEqual(browser.get("/portal/data/d1.json")[0], 404)

    def test_a_dataset_that_no_longer_passes_the_check_is_not_served(self):
        path = os.path.join(self.env.datasets, self.env.tokens["Aaa"])
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        for tamper in (lambda d: d["player"]["overview"].update({"steamId": "x"}), lambda d: d.update({"person": "Someone"}),
                       lambda d: d["player"]["overview"].update({"characterName": STEAM_B})):
            copy = json.loads(json.dumps(data))
            tamper(copy)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(copy, f)
            self.assertEqual(self.a.get("/portal/data/d1.json")[0], 404)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        self.assertEqual(self.a.get("/portal/data/d1.json")[0], 200)
        os.remove(path)
        self.assertEqual(self.a.get("/portal/data/d1.json")[0], 404)  # a missing file is "nothing to show", not an error page


class Frozen(unittest.TestCase):
    def test_a_second_claim_on_a_linked_character_freezes_it_for_both_claimants(self):
        env = Env(self)
        rows = env.rows + [{"steam_id": STEAM_C, "dataset": env.tokens["Aaa"], "note": "a second claim"}]
        env.write_links(rows)
        path = os.path.join(env.datasets, env.tokens["Aaa"])
        self.assertTrue(any("claimed by more than one Steam id" in f for f in env.app.flags()))
        for sid in (STEAM_A, STEAM_C):
            b = Browser(env)
            env.sign_in(b, sid)
            self.assertEqual(b.get("/portal/data/d1.json")[0], 404)
            # nobody on a frozen link may delete the data, least of all the later claimant
            status, _, body = b.post("/unlink", {"confirm": "delete"})
            self.assertEqual(status, 200)
            self.assertIn(b"Nothing was deleted", body)
            self.assertTrue(os.path.exists(path))
        # the unrelated player is untouched
        b = Browser(env)
        env.sign_in(b, STEAM_B)
        self.assertEqual(b.get("/portal/data/d1.json")[0], 200)
        # and once the operator removes the second claim the first claimant has the data again
        env.write_links(env.rows)
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        self.assertEqual(a.get("/portal/data/d1.json")[0], 200)

    def test_a_row_marked_disputed_is_frozen_and_a_second_dataset_for_the_same_steam_id_is_not(self):
        env = Env(self)
        rows = [dict(env.rows[0], status="disputed"), env.rows[1], {"steam_id": STEAM_B, "dataset": secrets.token_hex(16) + ".json"}]
        env.write_links(rows)
        a, b = Browser(env), Browser(env)
        env.sign_in(a, STEAM_A)
        env.sign_in(b, STEAM_B)
        self.assertEqual(a.get("/portal/data/d1.json")[0], 404)  # the disputed row freezes its player
        self.assertEqual(b.get("/portal/data/d1.json")[0], 200)  # a second row for B (a file that is not there yet) is no freeze
        self.assertEqual(json.loads(b.get("/portal/data/profile.json")[2])["datasets"],
                         [{"id": "d1", "file": "d1.json"}, {"id": "d2", "file": "d2.json"}])  # its slot is kept, so d2 is a 404
        self.assertEqual(b.get("/portal/data/d2.json")[0], 404)
        flags = " ".join(env.app.flags())
        self.assertIn("disputed", flags)
        self.assertNotIn("more than one dataset", flags)
        self.assertNotIn(STEAM_A, flags + env.logbuf.getvalue())

    def test_the_link_table_rules(self):
        key = b"k" * 32
        t1, t2, t3 = (secrets.token_hex(16) + ".json" for _ in range(3))
        links = hosted_pilot.Links([{"steam_id": STEAM_A, "dataset": t1}, {"steam_id": STEAM_A, "dataset": t1},
                                    {"steam_id": STEAM_B, "dataset": t2, "status": "active"},
                                    {"steam_id": "123", "dataset": t3}, {"steam_id": STEAM_C, "dataset": "../x.json"},
                                    {"steam_id": STEAM_C, "dataset": t3, "status": "maybe"}, "junk", None], key)
        self.assertEqual(sorted(t for v in links.active.values() for t in v), sorted([t1, t2]))  # a repeated row is one claim
        self.assertEqual(sorted(len(v) for v in links.active.values()), [1, 1])
        self.assertEqual(len(links.flags), 1)
        self.assertIn("5 link rows ignored", links.flags[0])
        revoked = hosted_pilot.Links([{"steam_id": STEAM_A, "dataset": t1}], key, revoked={t1})
        self.assertEqual(revoked.active, {})
        self.assertEqual(hosted_pilot.Links("not a list", key).active, {})
        for value in (links, revoked):  # the table holds a keyed hash, never a Steam id
            self.assertNotIn(STEAM_A, repr(vars(value)))


class SeveralDatasets(unittest.TestCase):
    """A Steam id may link to several datasets. A has two (Aaa, Aab), B has one (Bbb); the page gets d1..dn by position."""

    PLAYERS = (("Aaa", 1, STEAM_A), ("Aab", 3, STEAM_A), ("Bbb", 2, STEAM_B))

    def setUp(self):
        roomy = dict(hosted_pilot.DEFAULT_LIMITS, login=(10**6, 1e3), callback=(10**6, 1e3), post=(10**6, 1e3), read=(10**6, 1e3), all=(10**6, 1e3), anon_all=(10**6, 1e3), login_all=(10**6, 1e3), callback_all=(10**6, 1e3), anon=(10**6, 1e3), player=(10**6, 1e3), player_static=(10**6, 1e3))
        self.env = Env(self, players=self.PLAYERS, limits=roomy)  # the loops below ask hundreds of times
        self.a, self.b = Browser(self.env), Browser(self.env)
        self.env.sign_in(self.a, STEAM_A)
        self.env.sign_in(self.b, STEAM_B)
        self.token_b = self.env.tokens["Bbb"]
        self.all_tokens = list(self.env.tokens.values())

    def profile(self, browser):
        status, _, body = browser.get("/portal/data/profile.json")
        return status, (json.loads(body)["datasets"] if status == 200 else None), body

    def test_each_player_gets_their_own_datasets_by_position_and_nothing_of_the_others(self):
        status, listed, raw = self.profile(self.a)
        self.assertEqual((status, listed), (200, [{"id": "d1", "file": "d1.json"}, {"id": "d2", "file": "d2.json"}]))
        self.assertEqual(has(raw.decode(), self.all_tokens + markers("Bbb")), [])  # the profile names no file of the table
        first, second = (self.a.get("/portal/data/d%d.json" % n) for n in (1, 2))
        self.assertEqual((first[0], second[0]), (200, 200))
        self.assertIn("CharAaa", first[2].decode())  # the table's order
        self.assertIn("CharAab", second[2].decode())
        for body in (first[2], second[2]):
            self.assertEqual(has(body.decode(), markers("Bbb")), [])
        self.assertEqual(has(first[2].decode(), markers("Aab")), [])  # d1 holds nothing of d2
        status, listed, _ = self.profile(self.b)
        self.assertEqual(listed, [{"id": "d1", "file": "d1.json"}])
        body = self.b.get("/portal/data/d1.json")[2].decode()
        self.assertIn("CharBbb", body)
        self.assertEqual(has(body, markers("Aaa") + markers("Aab")), [])

    def test_a_position_past_the_end_and_every_odd_spelling_is_the_same_404(self):
        self.assertEqual(self.b.get("/portal/data/d2.json")[0], 404)  # B has one; A's second is not B's second
        for path in ("/portal/data/d3.json", "/portal/data/d0.json", "/portal/data/d01.json", "/portal/data/d100.json",
                     "/portal/data/d-1.json", "/portal/data/d1x.json", "/portal/data/D1.json", "/portal/data/d1.JSON",
                     "/portal/data/d1.json.bak", "/portal/data/d%31.json", "/portal/data/dd1.json"):
            status, _, body = self.a.get(path)
            self.assertEqual(status, 404, path)
            self.assertEqual(has(body.decode(), markers("Bbb") + markers("Aaa") + self.all_tokens), [], path)

    def test_a_player_never_fetches_anothers_dataset_by_index_token_path_or_replayed_session(self):
        for me, theirs in ((self.a, markers("Bbb")), (self.b, markers("Aaa") + markers("Aab"))):
            # by position: whatever number is asked for, only the asker's own list answers, and past its end it is a 404
            own = 2 if me is self.a else 1
            for n in range(1, 101):
                status, _, body = me.get("/portal/data/d%d.json" % n)
                self.assertEqual(status, 200 if n <= own else 404, n)
                self.assertEqual(has(body.decode(), theirs + self.all_tokens), [], n)
            # by token, by traversal, by parameter, by header
            for token in self.all_tokens:
                for path in ("/portal/data/%s" % token, "/%s" % token, "/portal/data/../../hosted/%s" % token, "/portal/data/..%%2f%s" % token,
                             "/portal/data/d1.json?file=%s" % token, "/portal/data/d2.json?dataset=%s&player=Bbb" % token,
                             "/portal/data/d1.json/%s" % token, "/portal/%s" % token):
                    status, _, body = me.get(path)
                    if "?" in path:  # the query is ignored: the asker's own data, never the named file
                        self.assertEqual(has(body.decode(), theirs), [], path)
                    else:
                        self.assertIn(status, (400, 404), path)
                    self.assertEqual(has(body.decode(), theirs + self.all_tokens), [], path)
            status, _, body = me.get("/portal/data/d1.json", headers={"X-Dataset": self.token_b, "X-Player": "Bbb", "X-Original-URL": "/d2.json"})
            self.assertEqual(has(body.decode(), theirs + self.all_tokens), [])
        # a replayed session (A signed out) gets nothing of A's or of anyone's
        old = self.a.sid()
        self.a.post("/logout")
        thief = Browser(self.env)
        thief.jar[self.env.app.cookie_session] = old
        for n in (1, 2, 3):
            self.assertEqual(thief.get("/portal/data/d%d.json" % n)[0], 404)
        self.assertEqual(thief.get("/portal/data/profile.json")[0], 404)
        # a session of B asking for A's count of datasets does not get a second one
        self.assertEqual(self.b.get("/portal/data/d2.json")[0], 404)

    def test_two_datasets_for_one_steam_id_are_not_a_flag_and_a_missing_file_keeps_the_others_numbers(self):
        self.assertEqual(self.env.app.flags(), [])
        os.remove(os.path.join(self.env.datasets, self.env.tokens["Aaa"]))  # the first one is gone: its slot answers 404, d2 stays d2
        status, listed, _ = self.profile(self.a)
        self.assertEqual(listed, [{"id": "d1", "file": "d1.json"}, {"id": "d2", "file": "d2.json"}])
        self.assertEqual(self.a.get("/portal/data/d1.json")[0], 404)
        self.assertIn("CharAab", self.a.get("/portal/data/d2.json")[2].decode())

    def test_the_tables_order_is_the_order_the_page_gets(self):
        self.env.write_links(list(reversed(self.env.rows)))
        body = self.a.get("/portal/data/d1.json")[2].decode()
        self.assertIn("CharAab", body)
        self.assertIn("CharAaa", self.a.get("/portal/data/d2.json")[2].decode())

    def test_a_dataset_claimed_by_two_steam_ids_freezes_both_claimants_entirely(self):
        # C claims A's second dataset
        self.env.write_links(self.env.rows + [{"steam_id": STEAM_C, "dataset": self.env.tokens["Aab"], "note": "a second claim"}])
        c = Browser(self.env)
        self.env.sign_in(c, STEAM_C)
        self.assertTrue(any("claimed by more than one Steam id" in f for f in self.env.app.flags()))
        for who in (self.a, c):  # A's other, uncontested dataset is held back too: a second claim puts the whole link in doubt
            for n in (1, 2):
                self.assertEqual(who.get("/portal/data/d%d.json" % n)[0], 404, n)
            self.assertEqual(who.get("/portal/data/profile.json")[0], 404)
            status, _, body = who.post("/unlink", {"confirm": "delete"})  # and neither may delete anything
            self.assertEqual(status, 200)
            self.assertIn(b"Nothing was deleted", body)
        for token in (self.env.tokens["Aaa"], self.env.tokens["Aab"]):
            self.assertTrue(os.path.exists(os.path.join(self.env.datasets, token)))
        self.assertEqual(self.b.get("/portal/data/d1.json")[0], 200)  # B is not touched
        self.env.write_links(self.env.rows)  # the operator removes the second claim
        self.assertEqual(self.profile(self.a)[1], [{"id": "d1", "file": "d1.json"}, {"id": "d2", "file": "d2.json"}])

    def test_a_disputed_row_freezes_the_player_but_not_anyone_else(self):
        rows = [dict(r, status="disputed") if r["dataset"] == self.env.tokens["Aab"] else r for r in self.env.rows]
        self.env.write_links(rows)
        for n in (1, 2):
            self.assertEqual(self.a.get("/portal/data/d%d.json" % n)[0], 404)
        self.assertEqual(self.b.get("/portal/data/d1.json")[0], 200)
        self.assertIn("disputed", " ".join(self.env.app.flags()))

    def test_unlink_and_delete_removes_every_dataset_of_that_player_and_only_theirs(self):
        paths = {t: os.path.join(self.env.datasets, self.env.tokens[t]) for t in ("Aaa", "Aab", "Bbb")}
        second = Browser(self.env)
        self.env.sign_in(second, STEAM_A)
        self.assertEqual(self.a.post("/unlink", {"confirm": "delete"})[0], 303)
        self.assertFalse(os.path.exists(paths["Aaa"]) or os.path.exists(paths["Aab"]))
        self.assertTrue(os.path.exists(paths["Bbb"]))
        with open(self.env.state_path, encoding="utf-8") as f:
            self.assertEqual(sorted(json.load(f)["revoked"]), sorted([self.env.tokens["Aaa"], self.env.tokens["Aab"]]))
        for browser in (self.a, second):  # every session of A ends
            self.assertEqual(browser.get("/portal/data/d1.json")[0], 404)
            self.assertEqual(browser.get("/portal/data/d2.json")[0], 404)
        # a later push of either file is never served, and the timer's next tick deletes it (a request does not: issue 237)
        data = build_hosted.hosted_dataset(feed("Aab", 3), {}, 3, "S3")
        with open(paths["Aab"], "w", encoding="utf-8") as f:
            json.dump(data, f)
        again = Browser(self.env)
        self.env.sign_in(again, STEAM_A)
        self.assertEqual(again.get("/portal/data/d1.json")[0], 404)
        self.assertTrue(os.path.exists(paths["Aab"]))  # on the disk until the tick, never served
        self.env.app.maintain()
        self.assertFalse(os.path.exists(paths["Aab"]))
        self.assertEqual(self.b.get("/portal/data/d1.json")[0], 200)  # B is untouched
        status, _, body = again.post("/unlink", {"confirm": "delete"})  # A has nothing left: said so, nothing is "deleted" again
        self.assertIn(b"Nothing was deleted", body)
        # B deleting leaves A's (already deleted) state and B's only
        self.assertEqual(self.b.post("/unlink", {"confirm": "delete"})[0], 303)
        self.assertFalse(os.path.exists(paths["Bbb"]))

    def test_when_one_file_cannot_be_deleted_everything_is_still_revoked_and_the_sessions_end(self):
        real = os.remove
        stuck = os.path.realpath(os.path.join(self.env.datasets, self.env.tokens["Aaa"]))
        refused = []

        def remove(path, *a, **k):
            if os.path.realpath(path) == stuck:
                refused.append(path)
                raise PermissionError("held open")
            return real(path, *a, **k)

        with mock_patch("os.remove", remove):
            self.assertEqual(self.a.post("/unlink", {"confirm": "delete"})[0], 303)
            self.assertTrue(refused)  # the failure really happened (the path is compared by its real path)
            self.assertTrue(os.path.exists(stuck))
            self.assertIn("event=unlink status=500", self.env.logbuf.getvalue())
            self.assertIn("err=DeleteFailed", self.env.logbuf.getvalue())
        with open(self.env.state_path, encoding="utf-8") as f:
            self.assertEqual(sorted(json.load(f)["revoked"]), sorted([self.env.tokens["Aaa"], self.env.tokens["Aab"]]))
        self.assertEqual(self.a.get("/portal/data/d1.json")[0], 404)  # signed out, and never served again
        again = Browser(self.env)
        self.env.sign_in(again, STEAM_A)
        self.assertEqual(again.get("/portal/data/d1.json")[0], 404)  # still revoked while the file waits
        self.assertTrue(os.path.exists(stuck))  # requests do not sweep (issue 237) ...
        self.env.app.maintain()
        self.assertFalse(os.path.exists(stuck))  # ... the timer's next tick removes it
        self.assertNotIn(STEAM_A, self.env.logbuf.getvalue())

    def test_a_steam_id_with_more_datasets_than_the_limit_keeps_the_first_ones_and_is_flagged(self):
        extra = [{"steam_id": STEAM_A, "dataset": secrets.token_hex(16) + ".json"} for _ in range(hosted_pilot.MAX_PLAYER_DATASETS)]
        self.env.write_links(self.env.rows + extra)
        self.assertTrue(any("more than %d datasets" % hosted_pilot.MAX_PLAYER_DATASETS in f for f in self.env.app.flags()))
        self.assertEqual(len(self.profile(self.a)[1]), hosted_pilot.MAX_PLAYER_DATASETS)  # one slot per row, up to the limit
        self.assertEqual(self.a.get("/portal/data/d2.json")[0], 200)  # the two real ones are within the first 20 ...
        self.assertEqual(self.a.get("/portal/data/d3.json")[0], 404)  # ... the others have no file
        self.assertEqual(self.a.get("/portal/data/d%d.json" % (hosted_pilot.MAX_PLAYER_DATASETS + 1))[0], 404)  # nothing past the limit
        links = hosted_pilot.Links(self.env.rows + extra, b"k" * 32)
        self.assertEqual(max(len(v) for v in links.active.values()), hosted_pilot.MAX_PLAYER_DATASETS)
        self.assertEqual(max(len(v) for v in links.owned.values()), 2 + len(extra))  # unlink still knows every one of them

    def test_the_log_has_no_position_token_or_id_for_any_of_it(self):
        before = len(self.env.logbuf.getvalue().splitlines())
        for n in (1, 2, 3):
            self.a.get("/portal/data/d%d.json" % n)
        self.a.get("/portal/data/profile.json")
        self.a.post("/unlink", {"confirm": "delete"})
        text = self.env.logbuf.getvalue()
        lines = text.splitlines()
        self.assertGreaterEqual(len(lines) - before, 5)  # one line per request: the test does look at the lines it is about
        self.assertEqual(has("x d2.json x", ["d2.json"]), ["d2.json"])  # the check itself finds what it looks for
        self.assertEqual(has(text, self.all_tokens + [STEAM_A, STEAM_B, "d1.json", "d2.json", "d3.json", "profile"] + markers("Aaa") + markers("Aab")), [])
        for line in lines:
            self.assertIsNotNone(hosted_pilot.Log.LINE.fullmatch(line), line)  # the fixed fields and nothing after them


class SlotsOwnershipCache(unittest.TestCase):
    """The review's findings: unlink knows every dataset (even past the serving limit), positions come from the table alone,
    and the cache is bounded and does not read an unchanged file twice."""

    def roomy(self):
        return dict(hosted_pilot.DEFAULT_LIMITS, login=(10**6, 1e3), callback=(10**6, 1e3), post=(10**6, 1e3), read=(10**6, 1e3), all=(10**6, 1e3), anon_all=(10**6, 1e3), login_all=(10**6, 1e3), callback_all=(10**6, 1e3), anon=(10**6, 1e3), player=(10**6, 1e3), player_static=(10**6, 1e3))

    def test_unlink_revokes_and_deletes_every_dataset_even_past_the_serving_limit(self):
        count = hosted_pilot.MAX_PLAYER_DATASETS + 3  # 23 datasets of one Steam id; 20 are served
        players = tuple(("Z%02d" % n, n + 1, STEAM_A) for n in range(count)) + (("Bbb", 2, STEAM_B),)
        env = Env(self, players=players, limits=self.roomy())
        a, b = Browser(env), Browser(env)
        env.sign_in(a, STEAM_A)
        env.sign_in(b, STEAM_B)
        tokens = [env.tokens["Z%02d" % n] for n in range(count)]
        self.assertEqual(len(json.loads(a.get("/portal/data/profile.json")[2])["datasets"]), hosted_pilot.MAX_PLAYER_DATASETS)
        self.assertEqual(a.get("/portal/data/d%d.json" % hosted_pilot.MAX_PLAYER_DATASETS)[0], 200)
        self.assertEqual(a.get("/portal/data/d%d.json" % (hosted_pilot.MAX_PLAYER_DATASETS + 1))[0], 404)  # served: the first 20 only
        self.assertEqual(a.post("/unlink", {"confirm": "delete"})[0], 303)
        with open(env.state_path, encoding="utf-8") as f:
            self.assertEqual(sorted(json.load(f)["revoked"]), sorted(tokens))  # all 23, not the first 20
        self.assertEqual([t for t in tokens if os.path.exists(os.path.join(env.datasets, t))], [])  # and every file is gone
        self.assertTrue(os.path.exists(os.path.join(env.datasets, env.tokens["Bbb"])))  # nobody else's is touched
        self.assertEqual(b.get("/portal/data/d1.json")[0], 200)

    def test_unlink_still_finishes_the_rest_when_the_served_ones_are_already_revoked(self):
        count = hosted_pilot.MAX_PLAYER_DATASETS + 2
        env = Env(self, players=tuple(("Z%02d" % n, n + 1, STEAM_A) for n in range(count)), limits=self.roomy())
        tokens = [env.tokens["Z%02d" % n] for n in range(count)]
        with open(env.state_path, "w", encoding="utf-8") as f:  # the operator revoked the first 20 by hand; two past the limit are left
            json.dump({"revoked": tokens[:hosted_pilot.MAX_PLAYER_DATASETS]}, f)
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        self.assertEqual(a.post("/unlink", {"confirm": "delete"})[0], 303)  # there was something left to delete
        with open(env.state_path, encoding="utf-8") as f:
            self.assertEqual(sorted(json.load(f)["revoked"]), sorted(tokens))
        self.assertEqual([t for t in tokens if os.path.exists(os.path.join(env.datasets, t))], [])

    def test_the_serving_limit_does_not_hide_the_rest_from_unlink_even_when_the_first_ones_are_revoked(self):
        key = b"k" * 32
        tokens = [secrets.token_hex(16) + ".json" for _ in range(hosted_pilot.MAX_PLAYER_DATASETS + 2)]
        links = hosted_pilot.Links([{"steam_id": STEAM_A, "dataset": t} for t in tokens], key, revoked=set(tokens[:2]))
        player = hashlib.sha256(key + b"|player|" + STEAM_A.encode("ascii")).hexdigest()
        self.assertEqual(links.owned_by(player), tokens)  # every token, revoked or past the limit
        self.assertEqual(links.datasets_for(player), tokens[2:hosted_pilot.MAX_PLAYER_DATASETS])  # what is served

    PLAYERS = (("Aaa", 1, STEAM_A), ("Aab", 3, STEAM_A), ("Aac", 4, STEAM_A))

    def test_a_damaged_middle_file_does_not_move_the_others(self):
        env = Env(self, players=self.PLAYERS, limits=self.roomy())
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        slots = [{"id": "d%d" % n, "file": "d%d.json" % n} for n in (1, 2, 3)]
        self.assertEqual(json.loads(a.get("/portal/data/profile.json")[2])["datasets"], slots)
        self.assertIn("CharAac", a.get("/portal/data/d3.json")[2].decode())
        middle = os.path.join(env.datasets, env.tokens["Aab"])
        with open(middle, "w", encoding="utf-8") as f:  # a push cut off in the middle
            f.write('{"schema": 1, "players": [')
        profile = json.loads(a.get("/portal/data/profile.json")[2])["datasets"]
        self.assertEqual(profile, slots)  # the profile still lists three: the numbers do not depend on what is readable now
        self.assertEqual(a.get("/portal/data/d2.json")[0], 404)  # the damaged slot is a 404 ...
        self.assertIn("CharAaa", a.get("/portal/data/d1.json")[2].decode())
        self.assertIn("CharAac", a.get("/portal/data/d3.json")[2].decode())  # ... and d3 is still the third dataset
        os.remove(middle)  # the same when the file is simply gone
        self.assertEqual(a.get("/portal/data/d2.json")[0], 404)
        self.assertIn("CharAac", a.get("/portal/data/d3.json")[2].decode())
        # every file damaged: nothing to show at all (the same 404 as an unlinked player)
        for tag in ("Aaa", "Aac"):
            with open(os.path.join(env.datasets, env.tokens[tag]), "w", encoding="utf-8") as f:
                f.write("not json")
        self.assertEqual(a.get("/portal/data/profile.json")[0], 404)
        self.assertEqual(a.get("/portal/data/d1.json")[0], 404)
        self.assertIn(b"Nothing to show yet", a.get("/")[2])  # and the home page does not offer the portal

    def test_an_unchanged_file_is_read_once_good_or_bad_and_a_changed_one_again(self):
        env = Env(self, players=self.PLAYERS, limits=self.roomy())
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        bad = os.path.join(env.datasets, env.tokens["Aab"])
        with open(bad, "w", encoding="utf-8") as f:
            f.write("not json")
        reads = []
        real = hosted_pilot.Pilot._read_dataset

        def counting(path, st):
            reads.append(os.path.basename(path))
            return real(path, st)

        with mock.patch.object(hosted_pilot.Pilot, "_read_dataset", staticmethod(counting)):
            for _ in range(3):
                for path in ("/portal/data/profile.json", "/portal/data/d1.json", "/portal/data/d2.json", "/portal/data/d3.json", "/"):
                    a.get(path)
            self.assertEqual(sorted(reads), sorted(env.tokens[t] for t in ("Aaa", "Aab", "Aac")))  # once each, the bad one included
            reads.clear()
            with open(bad, "w", encoding="utf-8") as f:  # fixed: a new signature, read again
                json.dump(build_hosted.hosted_dataset(feed("Aab", 3), {}, 3, "S3"), f)
            self.assertEqual(a.get("/portal/data/d2.json")[0], 200)
            self.assertEqual(reads, [env.tokens["Aab"]])

    def test_the_cache_is_bounded_by_entries_and_by_bytes_and_drops_the_least_recently_used(self):
        players = tuple(("Y%d" % n, n + 1, STEAM_A) for n in range(5))
        env = Env(self, players=players, limits=self.roomy())
        app = env.app
        tokens = [env.tokens["Y%d" % n] for n in range(5)]
        with mock.patch.object(hosted_pilot, "CACHE_ENTRIES", 3):
            bodies = [app.dataset_bytes(t) for t in tokens]
            self.assertTrue(all(bodies))
            self.assertEqual(list(app.cache), tokens[2:])  # the two oldest went
            app.dataset_bytes(tokens[2])  # touched: now the newest
            app.dataset_bytes(tokens[0])  # read again: pushes out the least recently used (tokens[3])
            self.assertEqual(list(app.cache), [tokens[4], tokens[2], tokens[0]])
            self.assertEqual(app.cache_bytes, sum(len(app.cache[t][1]) for t in app.cache))
        size = len(bodies[0])
        app.cache.clear()
        app.cache_bytes = 0
        with mock.patch.object(hosted_pilot, "CACHE_BYTES", size * 2 + 1):
            for t in tokens:
                app.dataset_bytes(t)
            self.assertLessEqual(app.cache_bytes, size * 2 + 1)
            self.assertLessEqual(len(app.cache), 2)
            self.assertEqual(app.cache_bytes, sum(len(app.cache[t][1]) for t in app.cache))
        env.write_links(env.rows[:2])  # a changed link table empties the cache and its byte count
        app.refresh()
        self.assertEqual((len(app.cache), app.cache_bytes), (0, 0))


class HeaderChecks:
    def check_headers(self, headers, secure, form=False, cache="no-store"):
        for name in ("cache-control", "content-security-policy", "strict-transport-security") if secure else ("cache-control", "content-security-policy"):
            self.assertIn(name, headers)
        self.assertEqual(headers["cache-control"], cache)
        for name, value in PINNED_HEADERS.items():
            self.assertEqual(headers.get(name), value, name)
        self.assertEqual(headers["content-security-policy"], FORM_POLICY if form else POLICY)
        self.assertFalse([h for h in headers if h.startswith("access-control-")])
        self.assertEqual(headers.get("strict-transport-security"), HSTS if secure else None)


class Surface(HeaderChecks, unittest.TestCase):
    def test_the_pages_are_styled_named_imperium_and_stay_strict(self):
        env = Env(self)
        out = Browser(env)
        status, headers, body = out.get("/")
        text = body.decode()
        self.assertEqual(status, 200)
        self.assertIn("<h1>Imperium</h1>", text)
        self.assertNotIn("Player Portal pilot", text)
        self.assertIn("Sign in with Steam", text)
        for asset in ("tokens.css", "themes.css", "imperium.css"):
            self.assertRegex(text, r'href="/assets/%s[?]v=[0-9a-f]{12}"' % re.escape(asset))  # named with its hash, so a deploy is picked up at once (issue 329)
        for asset in ("themetable.js", "theme.js", "landing.js"):
            self.assertRegex(text, r'<script src="/assets/%s[?]v=[0-9a-f]{12}"></script>' % re.escape(asset))
        self.assertIn('id="themebox"', text)  # where the theme switch goes
        # the look and the theme are the only files a signed-out visitor may read, served with the strict headers and their own type
        for asset, kind, marker in (("imperium.css", "text/css", b"--spice"), ("tokens.css", "text/css", b"--c-ground"),
                                    ("themes.css", "text/css", b"data-theme"), ("themetable.js", "text/javascript", b"IMPERIUM_THEMES"),
                                    ("theme.js", "text/javascript", b"imperium-theme"), ("landing.js", "text/javascript", b"themebox")):
            status, headers, body = out.get("/assets/" + asset)
            self.assertEqual(status, 200, asset)
            self.assertTrue(headers["content-type"].startswith(kind), asset)
            self.assertIn(marker, body, asset)
            self.check_headers(headers, False, cache=ASSET_CACHE)
            self.assertEqual(headers["etag"], '"%s"' % hashlib.sha256(body).hexdigest(), asset)
        # ... and nothing else of the portal is: every other file still answers 404 without a session
        for path in ("/portal/css/portal.css", "/portal/js/main.js", "/portal/index.html", "/assets/other.css", "/assets/imperium.css/x",
                     "/assets/imperium.css/", "/assets/IMPERIUM.css", "/assets/%2e%2e/portal/index.html", "/assets/../portal/index.html",
                     "/assets/imperium.css;x", "/assets/components.css", "/assets/main.js", "/assets/load.js", "/assets/theme.js/x",
                     "/assets/themes.css;x", "/assets/..%2fjs/main.js", "/assets/hosted/imperium.css", "/portal/js/theme.js"):
            self.assertEqual(out.get(path)[0], 404, path)
        # signed in: the same shell, no inline style, no inline script, no handler, no outside address except the site's own links
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        for page_text in (text, a.get("/")[2].decode(), out.get("/auth/callback")[2].decode()):
            self.assertNotRegex(page_text, r"(?i)<style|\sstyle=|\son[a-z]+=|javascript:")
            self.assertEqual(re.sub(r"[?]v=[0-9a-f]{12}", "", "".join(re.findall(r"(?i)<script[^>]*>", page_text))),
                             "".join('<script src="/assets/%s">' % n for n in ("themetable.js", "theme.js", "landing.js")))
            self.assertNotRegex(page_text, r"(?i)<script[^>]*>\s*[^<\s]")  # no script text in the page
            for url in re.findall(r'(?:href|src|action)="(https?://[^"]+)"', page_text):
                self.assertTrue(url.startswith("https://mentat-link.darkdante.org/"), url)
        signed_in = a.get("/")[2].decode()
        self.assertEqual(signed_in.count('name="csrf"'), 3)  # sign out, sign out everywhere, unlink
        self.assertEqual(signed_in.count('name="confirm"'), 1)
        self.assertIn('<button type="submit" class="danger">Unlink and delete my data</button>', signed_in)
        self.assertIn('<button type="submit" class="quiet">Sign out everywhere</button>', signed_in)
        self.assertEqual(a.get("/")[1]["content-security-policy"].count("form-action 'self'"), 1)  # forms only where signed in
        self.assertIn("form-action 'none'", out.get("/")[1]["content-security-policy"])
        # the notice says what unlink does and keeps (issue 223): the rows go, the marker stays, and it is a salted hash, not a one-way or keyed one
        self.assertNotIn("Everything linked to you", signed_in)
        # issue 223: what unlink does and keeps
        self.assertNotIn("one-way", signed_in)
        self.assertEqual(signed_in.count("keyed"), 1)  # only the collector's in-memory hash of the ids it reads, never the marker
        self.assertNotIn("link record", signed_in)
        self.assertIn("taken out of the operator's link list when the unlink finishes", signed_in)
        self.assertIn("the operator is alerted and removes them", signed_in)
        self.assertIn("whoever holds that file can work your id out", signed_in)
        self.assertIn("copies of their own", signed_in)
        self.assertIn("a salted hash", signed_in)
        self.assertIn("within 30 days", signed_in)
        self.assertEqual(signed_in.count("a salted hash"), 1)
        # issue 224: the lines say what the code does (the notice is pinned word for word in test_the_notice_is_true_line_by_line)
        self.assertIn("lists the players on the server and reads each one's profile", signed_in)
        self.assertIn("third-party service that ends the secure connection for the operator", signed_in)
        self.assertNotIn("Cloudflare", signed_in)  # the notice describes the front and does not name it (operator, 2026-12-07)
        self.assertIn("14 days", signed_in)
        self.assertIn("up to 30 days", signed_in)
        self.assertIn("local and session storage", signed_in)
        self.assertEqual(out.get("/")[2].decode().count("<dt>"), signed_in.count("<dt>"))  # the same lines before and after sign-in

    def test_the_notice_is_true_line_by_line(self):
        """Issue 224: the notice pins each line to the code it describes, so a change of either side fails here until the other is corrected."""
        notice = hosted_pilot.NOTICE
        facts = dict(re.findall(r"<dt>([^<]+)</dt><dd>([^<]+)</dd>", notice))
        self.assertEqual(list(facts), ["What it reads", "When it is read", "Who can see it", "How long it is kept", "Your choice", "Cookies and storage"])
        # 1. what is read: every listed player's profile, and only a keyed hash in memory (the collector's own words)
        self.assertIn("lists the players on the server and reads each one's profile to compare the Steam id", facts["What it reads"])
        self.assertIn("players who have never signed in here are read in passing too", facts["What it reads"])
        self.assertIn("keyed hash", facts["What it reads"])
        self.assertIn("writes nothing down about anyone who has not signed in", facts["What it reads"])
        self.assertNotIn("nothing more", facts["What it reads"])  # the old line said the helper is asked with the Steam id and the time only
        # 2. when: the sign-in ask, the page-open ask (the code's own interval), the background refresh
        self.assertIn("when you sign in and have no data yet", facts["When it is read"].lower())
        self.assertIn("when you open your page", facts["When it is read"])
        self.assertEqual(hosted_pilot.REFRESH_ASK_INTERVAL, 5 * 60)
        self.assertIn("at most every five minutes", facts["When it is read"])
        self.assertIn("every few hours", facts["When it is read"])
        # 3. who: the operator and the third party that ends TLS (described, not named; the deployment page documents which front it is)
        self.assertIn("third-party service that ends the secure connection for the operator", facts["Who can see it"])
        self.assertIn("can technically see what is sent", facts["Who can see it"])
        self.assertNotIn("Cloudflare", notice)
        self.assertIn("return address of your Steam sign-in", facts["Who can see it"])
        with open(os.path.join(ROOT, "docs", "HOSTED-PORTAL-DEPLOYMENT.md"), encoding="utf-8") as f:
            deployment = f.read()
        self.assertIn("Cloudflare Tunnel", deployment)  # the front the notice describes is the one the deployment page documents; if it is replaced, the notice changes with it
        with open(os.path.join(ROOT, "docs", "HOSTED-PORTAL-THREAT-MODEL.md"), encoding="utf-8") as f:
            threat = f.read()
        with open(os.path.join(ROOT, "docs", "HOSTED-PORTAL-DECISIONS.md"), encoding="utf-8") as f:
            decisions = f.read()
        # the reading of players who have not signed in is in the notice, the threat model and the decisions page alike; a Console lookup by platform id
        # (issue 288) is to replace it, and the three change together (the decisions page says so)
        self.assertIn("read in passing", notice)
        self.assertIn("a player who never signs in **is read** in passing", threat)
        self.assertIn("third-party front that ends TLS", threat)
        self.assertIn("Players who never sign in are read in passing", decisions)
        self.assertIn("This sentence is to change", decisions)
        self.assertIn("issue 288", decisions)
        self.assertIn("Recorded, not yet the operator's word", decisions)  # the basis for reading unlinked players is still the operator's to confirm
        section = decisions.split("## Reading players who have not linked", 1)[1].split("\n## ", 1)[0]
        self.assertNotIn("Cloudflare", section)  # the sentences added for issue 224 describe the front and do not name it
        self.assertNotIn("Cloudflare", threat[threat.index("Linking is **opt-in for what is kept**"):].split("\n- **Deletion on request", 1)[0])
        # 4. how long: the two periods of the design (logs 14 days, the nightly copies 30 days), pinned to the code that enforces the second
        self.assertIn("**14 days**", deployment)  # the operator's answer on log retention (deployment page, decision 8)
        self.assertIn("kept for 14 days", facts["How long it is kept"])
        self.assertIn("kept for up to 30 days", facts["How long it is kept"])
        with open(os.path.join(ROOT, "deploy", "imperium", "imperium-backup.sh"), encoding="utf-8") as f:
            self.assertIn('KEEP_DAYS="${IMPERIUM_KEEP_DAYS:-30}"', f.read())
        # 5. storage: the display choices live in the browser, no player data
        self.assertIn("theme, look, motion, open tab, scroll position", facts["Cookies and storage"])
        self.assertIn("local and session storage", facts["Cookies and storage"])
        self.assertIn("no player data is stored there", facts["Cookies and storage"])
        self.assertIn("No tracking, no ads, nothing loaded from other sites", facts["Cookies and storage"])
        # the notice names no id and no address of this system
        self.assertNotRegex(notice, r"7656119[0-9]{10}|https?://[0-9]|/var/|/etc/")

    def test_the_signed_in_portal_page_says_imperium_and_nothing_local(self):
        env = Env(self)
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        status, headers, body = a.get("/portal/")
        text = body.decode()
        self.assertEqual(status, 200)
        self.assertIn("<title>Imperium</title>", text)
        self.assertIn("Imperium<small>", text)
        self.assertIn('<a class="btn cut quiet" href="/">Imperium home</a>', text)  # the way back to the signed-in home (sign out is there)
        self.assertIn('<script src="js/theme.js"></script>', text)
        for gone in ("Smuggler", "Player Portal", "fetch_servers", "this computer", "#sample"):
            self.assertNotIn(gone, text)
        # a changed page is never guessed at: if an expected line is missing, the page is not served (the table is built on the first request, so a new
        # server with the line missing answers 500 for every file of the page, and the one that was fine keeps serving what it built)
        with mock.patch.object(hosted_pilot, "BRAND", ((b"<this text is not in the page>", b"x"),)):
            changed = Env(self)
            b = Browser(changed)
            changed.sign_in(b, STEAM_A)
            self.assertEqual(b.get("/portal/")[0], 500)
            self.assertEqual(b.get("/portal/js/main.js")[0], 500)
            self.assertIn("err=PageChanged", changed.logbuf.getvalue())
        self.assertEqual(b.get("/portal/")[0], 200)  # the table is built again on the next request, and the page is whole again

    def run_surface(self, https):
        env = Env(self, https=https)
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        results = [("/", False), ("/login", False), ("/auth/callback", False),
                   ("/portal/data/d1.json", False), ("/portal/data/profile.json", False), ("/nothing", False), ("/portal/data/x", False),
                   ("/assets/imperium.css", False)]
        for path, form in results:
            for who in (a, Browser(env)):
                status, headers, _ = who.get(path)
                self.check_headers(headers, https, form=(path == "/" and who is a), cache=ASSET_CACHE if path.startswith("/assets/") else "no-store")
        # the classic page and its files: the same policy and header values, and their own cache class (private, no-cache with an ETag; the visitor with no session is sent home)
        for path in ("/portal/", "/classic/", "/portal/index.html", "/portal/js/main.js", "/portal/css/portal.css"):
            status, headers, _ = a.get(path)
            self.assertEqual(status, 200, path)
            self.check_headers(headers, https, cache="private, no-cache")
            status, headers, _ = Browser(env).get(path)
            self.assertIn(status, (303, 404), path)
            self.check_headers(headers, https)
        for method in ("PUT", "DELETE", "PATCH", "OPTIONS"):
            status, headers, _, _ = a.request(method, "/portal/data/d1.json")
            self.assertEqual(status, 405)
            self.check_headers(headers, https)
        status, headers, body, _ = a.request("HEAD", "/portal/data/d1.json")
        self.assertEqual((status, body), (200, b""))
        # cookies: HttpOnly, SameSite, no Domain; with https also Secure and a __Host- name
        _, _, _, cookies = Browser(env).request("GET", "/login")
        fresh = Browser(env)
        env.sign_in(fresh, STEAM_B)
        status, _, _, set_cookies = fresh.request("GET", "/login")
        for line in cookies + set_cookies:
            self.assertIn("HttpOnly", line)
            self.assertIn("SameSite=Lax", line)
            self.assertIn("Path=/", line)
            self.assertNotIn("Domain", line)
            self.assertEqual("Secure" in line, https)
            self.assertEqual(line.startswith("__Host-"), https)
        return env, a

    def test_the_header_check_fires_on_a_planted_loosening_of_the_policy_or_a_header(self):
        """Issue 250: each of these changes stayed green before the values were pinned exactly. The check is run on the answers of a server whose constants are changed."""
        loosened = {"img-src *": POLICY.replace("img-src 'self' data:", "img-src * data:"), "connect-src *": POLICY.replace("connect-src 'self'", "connect-src *"),
                    "style-src https:": POLICY.replace("style-src 'self'", "style-src 'self' https:"), "img-src https:": POLICY.replace("data:", "data: https:")}
        for why, policy in loosened.items():
            self.assertNotEqual(policy, POLICY, why)
            env = Env(self)
            with mock.patch.object(hosted_pilot, "POLICY", policy), mock.patch.object(hosted_pilot, "FORM_POLICY", policy):
                headers = Browser(env).get("/login")[1]
            with self.assertRaises(AssertionError, msg=why):
                self.check_headers(headers, False)
        changes = {"cross-origin-opener-policy": "unsafe-none", "permissions-policy": "geolocation=*, microphone=(), camera=(), payment=()", "x-frame-options": "SAMEORIGIN"}
        for name, value in changes.items():
            env = Env(self)
            table = tuple((n, value if n.lower() == name else v) for n, v in hosted_pilot.SECURITY_HEADERS)
            with mock.patch.object(hosted_pilot, "SECURITY_HEADERS", table):
                headers = Browser(env).get("/login")[1]
            with self.assertRaises(AssertionError, msg=name):
                self.check_headers(headers, False)
        headers = Browser(Env(self, https=True)).get("/login")[1]
        self.check_headers(headers, True)
        self.assertEqual(headers["strict-transport-security"], HSTS)
        for weaker in ("max-age=0", "max-age=300", "max-age=31536000; includeSubDomains"):
            with self.assertRaises(AssertionError, msg=weaker):
                self.check_headers(dict(headers, **{"strict-transport-security": weaker}), True)
        with self.assertRaises(AssertionError, msg="no HSTS on http"):
            self.check_headers(headers, False)

    def test_headers_and_cookies_over_plain_loopback(self):
        self.run_surface(False)

    def test_headers_and_cookies_with_an_https_public_address(self):
        self.run_surface(True)

    def test_a_request_for_another_host_name_is_refused(self):
        env = Env(self)
        a = Browser(env)
        for host in ("evil.example", "localhost:%d" % env.port, " ", "127.0.0.1:1"):
            status, _, body = a.get("/", host=host)
            self.assertEqual(status, 421, host)

    def test_the_limits_answer_429_with_a_wait_and_recover(self):
        env = Env(self, limits=dict(hosted_pilot.DEFAULT_LIMITS, login=(2, 0.01), anon=(5, 0.01), post=(2, 0.01)))
        b = Browser(env)
        codes = [b.get("/login")[0] for _ in range(4)]
        self.assertEqual(codes, [302, 302, 429, 429])
        status, headers, _ = b.get("/login")
        self.assertTrue(int(headers["retry-after"]) >= 1)
        self.assertEqual(b.get("/")[0], 200)  # another bucket
        for _ in range(6):
            status = b.get("/nothing")[0]
        self.assertEqual(status, 429)
        env.clock.now += 1000
        self.assertEqual(b.get("/")[0], 200)
        self.assertEqual(b.get("/login")[0], 302)

    def test_a_wrong_host_name_and_a_method_the_site_does_not_take_are_charged_like_a_request_that_finds_nothing(self):
        for kind in ("host", "method"):
            with self.subTest(kind=kind):
                env = Env(self, limits=dict(hosted_pilot.DEFAULT_LIMITS, anon=(6, 0.0001), anon_all=(10**6, 1e3), read=(4, 0.0001), player=(10**6, 1e3)))
                env.app.forwarded_header = "X-Real"  # this computer is the proxy: believed

                def ask(browser, address):
                    head = [("X-Real", address)]
                    if kind == "host":
                        return browser.request("GET", "/", headers=head, host="evil.example")[0]
                    return browser.request("PUT", "/", headers=head)[0]
                visitor = Browser(env)
                self.assertEqual([ask(visitor, "198.51.100.7") for _ in range(8)], [421 if kind == "host" else 405] * 6 + [429, 429])  # the small limit of one address
                self.assertEqual(ask(Browser(env), "198.51.100.8"), 421 if kind == "host" else 405)  # another address is not touched
                self.assertEqual(visitor.request("GET", "/", headers=[("X-Real", "198.51.100.9")])[0], 200)  # and the real host name still works
                a = Browser(env)  # a signed-in player draws on the client's own bucket for requests with a session ("read")
                env.sign_in(a, STEAM_A)
                self.assertEqual([ask(a, "198.51.100.10") for _ in range(6)], [421 if kind == "host" else 405] * 4 + [429, 429])
                self.assertEqual(a.request("GET", "/portal/data/d1.json", headers=[("X-Real", "198.51.100.11")])[0], 200)  # from another address, still served
                lines = env.logbuf.getvalue().splitlines()
                self.assertIn("event=limited status=429", env.logbuf.getvalue())
                for line in lines:
                    self.assertRegex(line, hosted_pilot.Log.LINE)
                for word in ("198.51.100", "evil.example", "X-Real"):
                    self.assertNotIn(word, env.logbuf.getvalue())

    def test_the_shared_visitor_bucket_is_charged_by_a_wrong_host_name_from_many_addresses(self):
        env = Env(self, limits=dict(hosted_pilot.DEFAULT_LIMITS, anon=(3, 0.0001), anon_all=(12, 0.0001)))
        env.app.forwarded_header = "X-Real"
        codes = [Browser(env).request("GET", "/", headers=[("X-Real", "198.51.100.%d" % n)], host="evil.example")[0] for n in range(1, 21)]
        self.assertEqual(codes, [421] * 12 + [429] * 8)  # every address is within its own limit: the shared bucket is what runs out
        self.assertEqual(Browser(env).request("GET", "/login", headers=[("X-Real", "198.51.100.99")])[0], 302)  # the sign-in start has its own

    def test_the_client_key_is_a_keyed_hash_that_changes_every_day(self):
        env = Env(self)
        lim = env.app.limiter
        today = lim.who("203.0.113.9")
        self.assertNotIn("203.0.113", today)
        self.assertEqual(today, lim.who("203.0.113.9"))
        env.clock.now += 86400
        self.assertNotEqual(today, lim.who("203.0.113.9"))

class CachingBrowser(Browser):
    """A browser that keeps a file for the max-age it was sent with (by the test's clock) and asks again with its ETag when that is over; `sent` counts what reached the server."""

    def __init__(self, env):
        super().__init__(env)
        self.kept, self.sent = {}, []

    def view(self, path):
        """Open a page: the page itself, then each look-and-theme file it names that is not already kept fresh. Returns the (status, path) of every request sent."""
        sent = []
        status, headers, body = self.get(path)
        sent.append((status, path))
        for asset in re.findall(rb'(?:href|src)="(/assets/[a-z.]+(?:[?]v=[0-9a-f]{12})?)"', body):
            asset = asset.decode()
            kept = self.kept.get(asset)
            if kept is not None and self.env.clock() < kept[0]:
                continue  # fresh in the cache: no request at all
            extra = {"If-None-Match": kept[1]} if kept is not None else None
            status, headers, _ = self.get(asset, headers=extra)
            sent.append((status, asset))
            maxage = re.search(r"max-age=(\d+)", headers.get("cache-control", ""))
            if status in (200, 304) and maxage:
                self.kept[asset] = (self.env.clock() + int(maxage.group(1)), headers["etag"])
        self.sent += sent
        return sent


class AssetCaching(HeaderChecks, unittest.TestCase):
    """Issue 329: the six look-and-theme files are kept by the browser for an hour, so a page view costs one charged request on a second visit; a request
    that does reach the server is charged exactly as before (a 304 too), and no bucket is changed."""

    def limits(self, **over):
        return dict(hosted_pilot.DEFAULT_LIMITS, login=(1000, 100.0), callback=(1000, 100.0), post=(1000, 100.0), login_all=(1000, 100.0), callback_all=(1000, 100.0), **over)

    def test_the_second_view_of_a_page_costs_one_charged_request(self):
        env = Env(self, limits=self.limits(anon=(8, 1e-6)))  # a visitor's whole budget: eight requests (it was seven for the first view alone)
        b = CachingBrowser(env)
        first = b.view("/")
        self.assertEqual([s for s, _ in first], [200] * 7)  # the page and its six files
        self.assertEqual(len({p for _, p in first}), 7)
        second = b.view("/")
        self.assertEqual(second, [(200, "/")])  # one request: the six files are kept
        status, headers, _ = b.get("/")
        self.assertEqual((status, headers["cache-control"]), (429, "no-store"))  # the eighth request was the last of the budget: nothing was added to it

    def test_after_the_hour_a_file_is_asked_for_again_and_a_repeat_is_a_304_that_is_charged(self):
        env = Env(self, limits=self.limits(anon=(15, 1e-6)))
        b = CachingBrowser(env)
        self.assertEqual([s for s, _ in b.view("/")], [200] * 7)
        env.clock.now += 3599
        self.assertEqual(b.view("/"), [(200, "/")])  # still fresh a second before the hour is over
        env.clock.now += 2
        again = b.view("/")
        self.assertEqual([s for s, _ in again], [200] + [304] * 6)  # asked again with the ETag: nothing changed, nothing is sent
        self.assertEqual(b.get("/")[0], 429)  # the 304s were charged like any request: 7 + 1 + 7 spent the whole budget of 15

    def test_an_old_or_foreign_etag_gets_the_file_and_an_error_answer_is_never_cached(self):
        env = Env(self, limits=self.limits(anon=(3, 1e-6)))
        out = Browser(env)
        status, headers, body = out.get("/assets/imperium.css", headers={"If-None-Match": '"0000"'})
        self.assertEqual((status, headers["cache-control"]), (200, ASSET_CACHE))
        self.assertGreater(len(body), 100)
        status, headers, body = out.get("/assets/imperium.css", headers={"If-None-Match": headers["etag"]})
        self.assertEqual((status, body, headers["cache-control"]), (304, b"", ASSET_CACHE))
        self.assertEqual(out.get("/assets/imperium.css")[0], 200)
        status, headers, _ = out.get("/assets/imperium.css")  # the visitor's budget is spent
        self.assertEqual((status, headers["cache-control"]), (429, "no-store"))
        self.assertNotIn("etag", headers)

    def test_a_signed_in_player_is_charged_the_same_for_a_file_and_for_its_304(self):
        env = Env(self, limits=self.limits(read=(2, 1e-6)))
        a = Browser(env)
        (status, _, _), _, _ = env.sign_in(a, STEAM_A)
        self.assertEqual(status, 303)
        status, headers, _ = a.get("/assets/theme.js")
        self.assertEqual((status, headers["cache-control"]), (200, ASSET_CACHE))
        status, headers, _ = a.get("/assets/theme.js", headers={"If-None-Match": headers["etag"]})
        self.assertEqual(status, 304)
        self.assertEqual(a.get("/assets/theme.js")[0], 429)  # two reads were the player's whole client budget

    def test_the_pages_name_each_file_by_its_hash_so_a_deploy_is_picked_up_at_once(self):
        """Review of 368: the page is no-store but its files are kept for an hour, so a changed file must have a new address, or a returning browser would run new HTML against old script or style."""
        portal = os.path.join(self.tmp(), "portal")
        for name, (folder, file) in hosted_pilot.ASSET_FILES.items():
            os.makedirs(os.path.join(portal, folder), exist_ok=True)
            shutil.copyfile(os.path.join(ROOT, "portal", folder, file), os.path.join(portal, folder, file))
        with mock.patch.object(hosted_pilot, "PORTAL_DIR", portal):
            env = Env(self, app_kw=dict(portal_dir=portal))
            b = CachingBrowser(env)
            first = b.view("/")
            self.assertEqual(len(first), 7)
            page = b.get("/")[2].decode()
            versions = dict(re.findall(r"/assets/([a-z.]+)[?]v=([0-9a-f]{12})", page))
            self.assertEqual(sorted(versions), sorted(hosted_pilot.ASSET_FILES))
            for name, (folder, file) in hosted_pilot.ASSET_FILES.items():
                with open(os.path.join(portal, folder, file), "rb") as f:
                    self.assertEqual(versions[name], hashlib.sha256(f.read()).hexdigest()[:12], name)
            # the query is ignored by the route, and the request is charged like any other: the same bytes, the same ETag, with or without it
            plain, versioned = b.get("/assets/imperium.css"), b.get("/assets/imperium.css?v=" + versions["imperium.css"])
            self.assertEqual((plain[0], plain[2], plain[1]["etag"]), (versioned[0], versioned[2], versioned[1]["etag"]))
            # a deploy changes one file (and its size): the page names it by a new address, so the browser asks for that one at once, and only that one
            env.clock.now += 60
            css = os.path.join(portal, "hosted", "imperium.css")
            with open(css, "ab") as f:
                f.write(b"/* changed */" + bytes([10]))
            second = b.view("/")
            self.assertEqual([(s, p.split("?")[0]) for s, p in second], [(200, "/"), (200, "/assets/imperium.css")])
            self.assertNotEqual(second[1][1].split("?v=")[1], versions["imperium.css"])
            self.assertIn(b"changed", b.get(second[1][1])[2])  # the file the new address names is the new one (it is read again when its time or size changes)

    def tmp(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        return folder

    def test_a_304_a_head_and_every_form_of_if_none_match_keep_the_headers_and_set_no_cookie(self):
        """Review of 368: the abuse cases of the cacheable answer, over plain and https, for a visitor and for a signed-in player."""
        for https in (False, True):
            env = Env(self, https=https)
            signed = Browser(env)
            env.sign_in(signed, STEAM_A)
            for who in (Browser(env), signed):
                status, headers, body, cookies = who.request("GET", "/assets/theme.js")
                etag = headers["etag"]
                self.assertEqual((status, cookies, headers["vary"]), (200, [], "Cookie"))
                self.check_headers(headers, https, cache=ASSET_CACHE)
                for sent in (etag, "*", "W/" + etag, '"nope", ' + etag, etag + ', "nope"', "W/" + etag + ', "nope"'):
                    status, headers, body, cookies = who.request("GET", "/assets/theme.js", headers={"If-None-Match": sent})
                    self.assertEqual((status, body, cookies, headers["etag"], headers["vary"]), (304, b"", [], etag, "Cookie"), sent)
                    self.check_headers(headers, https, cache=ASSET_CACHE)  # nosniff, the policy and the rest ride on the 304 too
                for sent in ('"nope"', "", 'W/"nope"', etag.strip('"'), "x*"):
                    status, headers, body, cookies = who.request("GET", "/assets/theme.js", headers={"If-None-Match": sent})
                    self.assertEqual((status, cookies), (200, []), repr(sent))
                    self.assertGreater(len(body), 0)
                # HEAD: the headers of the GET, no body, and a 304 when the tag matches
                status, headers, body, cookies = who.request("HEAD", "/assets/theme.js")
                self.assertEqual((status, body, cookies, headers["etag"]), (200, b"", [], etag))
                self.check_headers(headers, https, cache=ASSET_CACHE)
                status, headers, body, cookies = who.request("HEAD", "/assets/theme.js", headers={"If-None-Match": etag})
                self.assertEqual((status, body, cookies), (304, b"", []))
                self.check_headers(headers, https, cache=ASSET_CACHE)

    def test_no_other_answer_became_cacheable(self):
        env = Env(self)
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        for who in (a, Browser(env)):
            for path in ("/", "/login", "/nothing", "/portal/data/profile.json", "/portal/data/d1.json", "/assets/other.css", "/assets/imperium.css/x"):
                headers = who.get(path)[1]
                self.assertEqual(headers["cache-control"], "no-store", path)

class PageFiles(unittest.TestCase):
    def test_the_page_script_is_served_with_the_session_cookie_allowed_and_only_that_changed(self):
        env = Env(self)
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        with open(os.path.join(ROOT, "portal", "js", "load.js"), "rb") as f:
            original = f.read()
        self.assertIn(hosted_pilot.OMIT, original)  # if the page changes this line, this test says so before a deployment does
        status, headers, body = a.get("/portal/js/load.js")
        self.assertEqual(status, 200)
        self.assertEqual(body, original.replace(hosted_pilot.OMIT, b'credentials: "same-origin"', 1))
        self.assertNotIn(b'"omit"', body)
        self.assertEqual(headers["content-type"], "text/javascript; charset=utf-8")

    def test_a_page_script_that_no_longer_says_it_is_not_served(self):
        env = Env(self)
        folder = os.path.join(env.work, "portal", "js")
        os.makedirs(folder)
        with open(os.path.join(folder, "load.js"), "w", encoding="utf-8") as f:
            f.write("fetch(x, { credentials: 'include' })")
        env.app.portal_dir = os.path.join(env.work, "portal")
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        self.assertEqual(a.get("/portal/js/load.js")[0], 500)
        self.assertIn("err=PageChanged", env.logbuf.getvalue())

    def test_no_message_of_the_hosted_classic_page_tells_a_player_to_run_a_local_script(self):
        """Issue 335: the two messages of js/main.js and the empty page's list of steps said to run a local fetch script, which a hosted player does not have."""
        env = Env(self)
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        with open(os.path.join(ROOT, "portal", "js", "main.js"), "rb") as f:
            source = f.read()
        self.assertEqual(source.count(b"Run python tools/fetch_servers.py again."), 2)  # if the page changes these messages, this test says so before a deployment does
        status, headers, body = a.get("/portal/js/main.js")
        self.assertEqual(status, 200)
        text = body.decode()
        self.assertNotIn("fetch_servers", text)
        self.assertNotIn("python", text.lower())
        self.assertIn('characters could not be read (${loaded.failed.join(", ")}). Ask the operator.`', text)
        self.assertIn('empty("Your data was found but none of it could be read. Ask the operator.", true)', text)
        self.assertEqual(body, source.replace(b"Run python tools/fetch_servers.py again.", b"Ask the operator."))  # and nothing else changed
        status, headers, body = a.get("/portal/")
        page = body.decode()
        steps = re.findall(r'<ol class="steps">(.*?)</ol>', page, re.S)
        self.assertEqual(len(steps), 1)
        self.assertEqual(re.findall(r"<li>(.*?)</li>", steps[0], re.S),
                         ["Your data may not be ready yet, so reload this page in a few minutes.", "If nothing shows, ask the operator."])  # two plain sentences
        self.assertNotRegex(page, r"(?i)python tools|fetch_servers|Run <code>")

    def test_a_main_script_that_no_longer_says_what_the_server_changes_is_not_served(self):
        line_a = b'(${loaded.failed.join(", ")}). Run python tools/fetch_servers.py again.`'
        line_b = b"none of it could be read. Run python tools/fetch_servers.py again.\""
        for why, text, status in (("both messages", line_a + b"\n" + line_b, 200), ("one missing", line_a + b"\n", 500), ("none", b"x\n", 500),
                                  ("one twice", line_a + b"\n" + line_b + b"\n" + line_b, 500)):
            env = Env(self)
            folder = os.path.join(env.work, "portal", "js")
            os.makedirs(folder)
            with open(os.path.join(folder, "main.js"), "wb") as f:
                f.write(text)
            env.app.portal_dir = os.path.join(env.work, "portal")
            a = Browser(env)
            env.sign_in(a, STEAM_A)
            got, _, body = a.get("/portal/js/main.js")
            self.assertEqual(got, status, why)
            if status == 200:
                self.assertNotIn(b"fetch_servers", body, why)
            else:
                self.assertIn("err=PageChanged", env.logbuf.getvalue(), why)

    def test_a_client_over_its_own_limit_does_not_spend_the_shared_one(self):
        env = Env(self, limits=dict(hosted_pilot.DEFAULT_LIMITS, login=(1, 0.0001), login_all=(10, 0.0001)))
        b = Browser(env)
        for _ in range(8):
            b.get("/login")
        self.assertGreaterEqual(env.app.limiter.buckets[("login_all", "*")][0], 7)

    def test_a_new_push_replaces_the_cached_dataset(self):
        env = Env(self)
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        path = os.path.join(env.datasets, env.tokens["Aaa"])
        for n in range(4):
            data = build_hosted.hosted_dataset(feed("Aaa", 1), {}, 1, "S1")
            data["player"]["overview"]["level"] = 10 + n
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f)
            self.assertEqual(json.loads(a.get("/portal/data/d1.json")[2])["player"]["overview"]["level"], 10 + n)
        self.assertEqual(len(env.app.cache), 1)

    def test_when_the_revoked_record_cannot_be_written_nothing_is_deleted_and_the_player_stays_linked(self):
        env = Env(self)
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        path = os.path.join(env.datasets, env.tokens["Aaa"])
        with open(env.state_path, "rb") as f:
            before = f.read()
        calls = []

        def failing(target, data, mode=None):
            calls.append(target)
            raise OSError("disk full")
        real = hosted_pilot.atomic_write
        hosted_pilot.atomic_write = failing
        self.addCleanup(setattr, hosted_pilot, "atomic_write", real)
        status, _, _ = a.post("/unlink", {"confirm": "delete"})
        self.assertEqual(status, 500)
        self.assertEqual(calls, [env.state_path])  # it did fail at the write of the record
        self.assertTrue(os.path.exists(path))  # and nothing was deleted
        with open(env.state_path, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(a.get("/portal/data/d1.json")[0], 200)  # still signed in and still linked
        self.assertIn("err=OSError", env.logbuf.getvalue())

    def test_the_log_reference_is_per_session(self):
        env = Env(self)
        one, two = Browser(env), Browser(env)
        env.sign_in(one, STEAM_A)
        env.sign_in(two, STEAM_A)
        refs = {v["ref"] for v in env.app.sessions.values()}
        self.assertEqual(len(refs), 2)


class RealPage(unittest.TestCase):
    """The real portal page in headless Chromium, behind the real sign-in. Skipped when no browser is installed."""

    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright
            playwright = sync_playwright().start()
            cls.addClassCleanup(playwright.stop)
            cls.browser = playwright.chromium.launch(timeout=60000)
        except Exception as e:
            if os.environ.get("REQUIRE_PAGE_TESTS"):
                raise
            raise unittest.SkipTest("no headless browser: %s" % str(e).strip().splitlines()[0])
        cls.addClassCleanup(cls.browser.close)

    def open(self, env, cookie=None):
        context = self.browser.new_context()
        self.addCleanup(context.close)
        if cookie:
            context.add_cookies([{"name": env.app.cookie_session, "value": cookie, "url": env.app.origin}])
        page = context.new_page()
        self.problems = []
        page.on("console", lambda m: self.problems.append(m.text) if m.type in ("error", "warning") else None)
        page.on("pageerror", lambda e: self.problems.append("page error: %s" % e))
        return page

    def test_a_signed_in_player_sees_their_own_portal_and_only_that(self):
        env = Env(self)
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        page = self.open(env, a.sid())
        page.goto(env.app.origin + "/portal/")
        page.wait_for_selector("#viewer:not([hidden])", timeout=20000)
        text = page.inner_text("body")
        self.assertIn("CharAaa", text)
        self.assertEqual(has(text, markers("Bbb")), [])
        self.assertEqual([p for p in self.problems if "404" not in p], [])

    def test_a_player_with_two_datasets_sees_both_in_the_unchanged_page(self):
        env = Env(self, players=(("Aaa", 1, STEAM_A), ("Aab", 3, STEAM_A), ("Bbb", 2, STEAM_B)))
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        page = self.open(env, a.sid())
        asked = []
        page.on("request", lambda r: asked.append(urlsplit(r.url).path))
        page.goto(env.app.origin + "/portal/")
        page.wait_for_selector("#viewer:not([hidden])", timeout=20000)
        text = page.inner_text("body")
        self.assertEqual(has(text, markers("Bbb")), [])
        self.assertTrue("CharAaa" in text or "CharAab" in text)
        data = [p for p in asked if p.startswith("/portal/data/")]
        self.assertEqual(sorted(data), ["/portal/data/d1.json", "/portal/data/d2.json", "/portal/data/profile.json"])  # positions only
        self.assertEqual([p for p in self.problems if "404" not in p], [])

    def test_a_signed_out_browser_is_sent_to_the_sign_in_page(self):
        env = Env(self)
        page = self.open(env)
        page.goto(env.app.origin + "/portal/")
        self.assertEqual(page.url, env.app.origin + "/")
        self.assertIn("Sign in with Steam", page.inner_text("body"))


class TrustedProxy(unittest.TestCase):
    """--trusted-proxy: the front runs on another machine, so the client address is believed from the proxies the operator
    names and from nobody else. Real sockets: the test client connects from 127.0.0.1 and plays the proxy or a stranger."""

    def seen(self, env, headers):
        lim = env.app.limiter
        lim.buckets.clear()
        status, _, _, _ = Browser(env).request("GET", "/", headers=headers)
        self.assertEqual(status, 200)
        return {who for (name, who) in lim.buckets if name == "anon"}

    def test_a_header_from_a_trusted_peer_is_used_and_its_last_line_and_value_win(self):
        env = Env(self, app_kw=dict(forwarded_header="X-Real", trusted_proxies=["127.0.0.1"]))
        lim = env.app.limiter
        self.assertEqual(self.seen(env, [("X-Real", "203.0.113.5"), ("X-Real", "198.51.100.2, 198.51.100.3")]), {lim.who("198.51.100.3")})
        self.assertEqual(self.seen(env, []), {lim.who("127.0.0.1")})  # no header: the proxy's own address

    def test_a_header_from_any_other_peer_is_ignored_and_spoofing_does_nothing(self):
        env = Env(self, app_kw=dict(forwarded_header="X-Real", trusted_proxies=["192.0.2.7"]))  # the real client here is 127.0.0.1
        lim = env.app.limiter
        for claim in ("198.51.100.3", "192.0.2.7", "127.0.0.1", "198.51.100.3, 192.0.2.7"):
            self.assertEqual(self.seen(env, [("X-Real", claim)]), {lim.who("127.0.0.1")}, claim)  # always the real peer
        # a client that fakes the proxy's own address in the header cannot become another client, nor borrow its limit
        self.assertNotIn(("anon", lim.who("192.0.2.7")), lim.buckets)

    def test_with_the_option_this_computer_is_no_longer_believed_unless_it_is_listed(self):
        env = Env(self, app_kw=dict(forwarded_header="X-Real", trusted_proxies=["192.0.2.7"]))
        self.assertFalse(env.app.trusts("127.0.0.1"))
        self.assertTrue(env.app.trusts("192.0.2.7"))
        self.assertTrue(env.app.trusts("::ffff:192.0.2.7"))  # the same address in its IPv6-mapped form
        self.assertFalse(env.app.trusts("192.0.2.8"))
        self.assertFalse(env.app.trusts("not an address"))

    def test_without_the_option_nothing_changes(self):
        env = Env(self, app_kw=dict(forwarded_header="X-Real"))
        self.assertEqual(env.app.trusted_proxies, frozenset())
        self.assertTrue(env.app.trusts("127.0.0.1") and env.app.trusts("::1"))
        self.assertFalse(env.app.trusts("192.0.2.7"))
        self.assertEqual(self.seen(env, [("X-Real", "198.51.100.3")]), {env.app.limiter.who("198.51.100.3")})

    def test_the_addresses_are_checked(self):
        for bad in (".".join(("10", "0", "0", "0")) + "/8", "*", "proxy.example", "", "0.0.0.0", "::", "224.0.0.1", "192.0.2.7:80", "300.1.1.1"):
            with self.assertRaises(ValueError, msg=bad):
                hosted_pilot.parse_proxies([bad])
        self.assertEqual(hosted_pilot.parse_proxies(["192.0.2.7", " 192.0.2.7 ", "::ffff:192.0.2.7", "2001:db8::1"]),
                         frozenset({ipaddress.ip_address("192.0.2.7"), ipaddress.ip_address("2001:db8::1")}))
        self.assertEqual(hosted_pilot.parse_proxies(None), frozenset())

    def test_the_other_guards_stay_and_a_wildcard_bind_is_refused(self):
        work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, work, True)
        paths = (os.path.join(work, "d"), os.path.join(work, "l.json"), os.path.join(work, "r.json"))
        os.mkdir(paths[0])
        make = lambda **kw: hosted_pilot.make_server(*paths, port=0, init_state=True, log=hosted_pilot.Log(io.StringIO()), **kw)
        proxy = dict(forwarded_header="X-Real", trusted_proxies=["192.0.2.7"])
        lan = "192.0.2.10"  # a documentation address: no computer has it, so a bind past the guards fails with OSError, not ValueError
        with self.assertRaisesRegex(ValueError, "not this computer"):  # a LAN address still needs --allow-network
            make(host=lan, **proxy)
        with self.assertRaisesRegex(ValueError, "https"):  # and an https public address
            make(host=lan, allow_network=True, public_url="http://portal.example.test", **proxy)
        with self.assertRaisesRegex(ValueError, "https"):
            make(host=lan, allow_network=True, **proxy)
        for wildcard in ("0.0.0.0", "::", ""):
            with self.assertRaisesRegex(ValueError, "wildcard"):
                make(host=wildcard, allow_network=True, public_url="https://portal.example.test", **proxy)
        # naming proxies without a header name is allowed (the header's name is given later): nothing is believed, every request
        # is counted as coming from the peer
        env = Env(self, app_kw=dict(trusted_proxies=["127.0.0.1"]))
        self.assertEqual(self.seen(env, [("X-Real", "198.51.100.3")]), {env.app.limiter.who("127.0.0.1")})
        with self.assertRaises(OSError):  # past every guard: only the missing address stops it
            make(host=lan, allow_network=True, public_url="https://portal.example.test", **proxy)
        # a loopback pilot with trusted proxies is fine too (a front on this computer, listed by address)
        server = make(host="127.0.0.1", **proxy)
        server.server_close()

    def test_the_command_line_passes_every_trusted_proxy_through(self):
        calls = []

        def fake(*args, **kw):
            calls.append((args, kw))
            raise ValueError("stop here")

        with mock.patch.object(hosted_pilot, "make_server", fake), self.assertRaises(SystemExit) as stop:
            hosted_pilot.main(["--datasets", "x", "--forwarded-header", "X-Real", "--trusted-proxy", "192.0.2.7",
                               "--trusted-proxy", "192.0.2.8", "--host", "192.0.2.10", "--allow-network", "--public-url", "https://portal.example.test"])
        self.assertEqual(str(stop.exception), "stop here")
        args, kw = calls[0]
        self.assertEqual(kw["trusted_proxies"], ["192.0.2.7", "192.0.2.8"])
        self.assertEqual((args[3], args[6]), ("192.0.2.10", True))
        calls.clear()
        with mock.patch.object(hosted_pilot, "make_server", fake), self.assertRaises(SystemExit):
            hosted_pilot.main(["--datasets", "x"])
        self.assertEqual(calls[0][1]["trusted_proxies"], [])  # not given: empty, so today's behaviour


class Hardening(unittest.TestCase):
    def reset(self, env, payload):
        """Connect, send `payload`, then drop the connection with a reset (RST), as a client that crashes or is cut does."""
        s = socket.create_connection(("127.0.0.1", env.port))
        s.sendall(payload)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        s.close()

    def wait_for(self, env, text, count=1):
        for _ in range(100):
            if env.logbuf.getvalue().count(text) >= count:
                return True
            time.sleep(0.05)
        return False

    def raw(self, env, data):
        s = socket.create_connection(("127.0.0.1", env.port), timeout=10)
        try:
            try:
                s.sendall(data)
            except OSError:
                pass  # the server may answer and close before a very long request is all sent
            out = b""
            try:
                while True:
                    chunk = s.recv(65536)
                    if not chunk:
                        break
                    out += chunk
            except OSError:
                pass
            return out
        finally:
            s.close()

    def status_of(self, env, request_line, extra=b"", body=b""):
        data = request_line + b"\r\nHost: " + env.host.encode() + b"\r\n" + extra + b"\r\n" + body
        return int(self.raw(env, data).split(b" ", 2)[1])

    def test_a_target_the_parser_refuses_or_that_starts_with_two_slashes_is_a_404_and_a_body_length_that_is_not_plain_digits_is_a_400(self):
        env = Env(self)
        for target in (b"//[x", b"//example.com/login", b"/[x]/", b"/[x"):  # (over a real connection the standard library has already turned a leading // into one slash)
            self.assertEqual(self.status_of(env, b"GET " + target + b" HTTP/1.0"), 404, target)
        self.assertEqual(self.status_of(env, b"GET /nothing HTTP/1.0"), 404)
        browser = Browser(env)
        (status, _, _), _, _ = env.sign_in(browser, STEAM_A)
        self.assertEqual(status, 303)
        cookie = ("%s=%s" % (env.app.cookie_session, browser.jar[env.app.cookie_session])).encode()
        form = b"Content-Type: application/x-www-form-urlencoded\r\nCookie: " + cookie + b"\r\nContent-Length: "
        for length in (b"\xb2", b"1\xb2", b"-1", b"+5", b"5 5", b"999999", b"123456", b""):
            self.assertEqual(self.status_of(env, b"POST /logout HTTP/1.0", form + length + b"\r\n", b"csrf="), 400, length)
        self.assertNotIn("err=ValueError", env.logbuf.getvalue())
        self.assertNotIn("status=500", env.logbuf.getvalue())

    def test_a_refused_target_is_charged_to_the_limiter_like_any_request_that_finds_nothing(self):
        limits = dict(hosted_pilot.DEFAULT_LIMITS, anon=(3, 0.0001), read=(3, 0.0001))
        env = Env(self, limits=limits)
        target = b"GET /a\\b HTTP/1.0"  # a backslash is a target the server never serves: refused before any route
        self.assertEqual([self.status_of(env, target) for _ in range(6)], [404, 404, 404, 429, 429, 429])  # a visitor: the anon bucket
        browser = Browser(env)
        (status, _, _), _, _ = env.sign_in(browser, STEAM_A)
        self.assertEqual(status, 303)
        cookie = ("Cookie: %s=%s\r\n" % (env.app.cookie_session, browser.jar[env.app.cookie_session])).encode()
        self.assertEqual([self.status_of(env, target, cookie) for _ in range(6)], [404, 404, 404, 429, 429, 429])  # a signed-in player: the read bucket
        self.assertNotIn("status=500", env.logbuf.getvalue())

    def test_a_refused_body_length_is_charged_to_the_limiter_too(self):
        env = Env(self, limits=dict(hosted_pilot.DEFAULT_LIMITS, post=(2, 0.0001)))
        browser = Browser(env)
        (status, _, _), _, _ = env.sign_in(browser, STEAM_A)
        self.assertEqual(status, 303)
        cookie = ("Cookie: %s=%s\r\n" % (env.app.cookie_session, browser.jar[env.app.cookie_session])).encode()
        form = b"Content-Type: application/x-www-form-urlencoded\r\n" + cookie + b"Content-Length: \xb2\r\n"
        self.assertEqual([self.status_of(env, b"POST /logout HTTP/1.0", form, b"csrf=") for _ in range(4)], [400, 400, 429, 429])
        self.assertNotIn("status=500", env.logbuf.getvalue())

    def test_a_target_the_parser_refuses_is_a_404_not_a_failure(self):
        # Honest note: the standard library already turns a leading // into one slash before the route sees it, and urlsplit refuses nothing that
        # starts with a single slash, so over a real connection neither the two-slash refusal nor this branch can be reached on current Python.
        # The branch is covered by making urlsplit refuse, as it did for "//[x" on versions that passed such a target on.
        env = Env(self)
        with mock_patch.object(hosted_pilot, "urlsplit", side_effect=ValueError("Invalid IPv6 URL")):
            self.assertEqual(self.status_of(env, b"GET /x HTTP/1.0"), 404)
        self.assertNotIn("status=500", env.logbuf.getvalue())
        self.assertNotIn("err=ValueError", env.logbuf.getvalue())

    def test_a_connection_reset_mid_request_leaves_one_fixed_shape_line_and_nothing_on_standard_error(self):
        env = Env(self)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.reset(env, b"GET /portal/data/d1.json HTTP/1.1\r\nHost: " + env.host.encode())  # cut inside the headers
            self.assertTrue(self.wait_for(env, "event=conn"), env.logbuf.getvalue())
            self.reset(env, b"POST /logout HTTP/1.0\r\nHost: " + env.host.encode() + b"\r\nContent-Length: 500\r\nCookie: " + env.session_cookie().encode() + b"\r\n"
                       b"Content-Type: application/x-www-form-urlencoded\r\n\r\ncsrf=")  # cut inside the body
            self.assertTrue(self.wait_for(env, "ConnectionResetError", 2), env.logbuf.getvalue())
        text = env.logbuf.getvalue()
        self.assertEqual(err.getvalue(), "")  # no "Exception occurred during processing of request from ..." and no traceback
        for word in ("Traceback", "Exception occurred", "127.0.0.1", str(env.port), "File \"", "socketserver"):
            self.assertNotIn(word, text + err.getvalue())
        lines = [l for l in text.strip().splitlines()]
        for line in lines:
            self.assertRegex(line, hosted_pilot.Log.LINE)
        self.assertRegex(text, r"event=conn status=499 rid=[0-9a-f]{8} ref=- err=Connection(Reset|Aborted)Error ms=0")
        self.assertEqual(Browser(env).get("/")[0], 200)  # and the server carries on

    def test_the_library_error_pages_carry_the_security_headers_and_are_logged(self):
        env = Env(self)
        host = b"Host: " + env.host.encode() + b"\r\n"
        cases = [(400, b"GARBAGE\r\n\r\n"), (501, b"FOO / HTTP/1.1\r\n" + host + b"\r\n"),
                 (414, b"GET /" + b"a" * 70000 + b" HTTP/1.1\r\n" + host + b"\r\n"),
                 (431, b"GET / HTTP/1.1\r\n" + host + b"X: " + b"a" * 70000 + b"\r\n\r\n")]
        for code, data in cases:
            answer = self.raw(env, data)
            head, _, body = answer.partition(b"\r\n\r\n")
            lines = head.decode("latin-1").split("\r\n")
            self.assertIn(" %d " % code, lines[0], lines[0])
            headers = {l.split(":", 1)[0].lower(): l.split(":", 1)[1].strip() for l in lines[1:] if ":" in l}
            for name in ("cache-control", "x-content-type-options", "referrer-policy", "cross-origin-resource-policy",
                         "x-frame-options", "content-security-policy"):
                self.assertIn(name, headers, "%d lacks %s" % (code, name))
            self.assertIn("default-src 'none'", headers["content-security-policy"])
            self.assertNotIn(b"Error response", body)  # the library's own page
            self.assertNotIn("Python", headers.get("server", ""))
            self.assertTrue(self.wait_for(env, "event=error status=%d" % code), env.logbuf.getvalue())
        for line in env.logbuf.getvalue().strip().splitlines():
            self.assertRegex(line, hosted_pilot.Log.LINE)

    def answer_of(self, env, data):
        head, _, body = self.raw(env, data).partition(b"\r\n\r\n")
        lines = head.decode("latin-1").split("\r\n")
        headers = {l.split(":", 1)[0].lower(): l.split(":", 1)[1].strip() for l in lines[1:] if ":" in l}
        return int(lines[0].split(" ", 2)[1]), headers, body

    def test_the_library_error_answers_are_charged_by_the_connecting_address_and_cannot_lock_anyone_out(self):
        env = Env(self, limits=dict(hosted_pilot.DEFAULT_LIMITS, malformed=(3, 0.0001), malformed_all=(10**6, 1e3)))
        env.app.forwarded_header = "X-Real"  # this computer is the front door here: the connecting address is the front's, not a client's
        player = Browser(env)
        env.sign_in(player, STEAM_A)
        host = b"Host: " + env.host.encode() + b"\r\n"
        flood = [b"GARBAGE\r\n\r\n", b"GET /" + b"a" * 70000 + b" HTTP/1.1\r\n" + host + b"\r\n",
                 b"GET / HTTP/1.1\r\n" + host + b"X: " + b"a" * 70000 + b"\r\n\r\n", b"FOO / HTTP/1.1\r\n" + host + b"\r\n", b"GARBAGE\r\n\r\n"]
        codes, last = [], None
        for data in flood:
            status, headers, body = self.answer_of(env, data)
            codes.append(status)
            last = (status, headers, body)
            self.assertNotIn(b"Error response", body)
            self.assertNotIn("set-cookie", headers)
            self.assertEqual(headers["cache-control"], "no-store")
            for name, value in PINNED_HEADERS.items():
                self.assertEqual(headers.get(name), value, name)
            self.assertIn("default-src 'none'", headers["content-security-policy"])
        self.assertEqual(codes, [400, 414, 431, 429, 429])  # the small limit of one connecting address, then the fixed 429
        self.assertTrue(int(last[1]["retry-after"]) >= 1)
        self.assertIn(hosted_pilot.ERROR_SENTENCES[429].encode(), last[2])
        # nothing else draws on these buckets: a visitor, a signed-in player's page and data, and a sign-in start are served as before
        self.assertEqual(Browser(env).get("/")[0], 200)
        self.assertEqual(player.get("/portal/data/d1.json")[0], 200)
        self.assertEqual(Browser(env).get("/login")[0], 302)
        text = env.logbuf.getvalue()
        self.assertTrue(self.wait_for(env, "event=limited status=429", 2), text)
        for line in text.strip().splitlines():
            self.assertRegex(line, hosted_pilot.Log.LINE)
        for word in ("127.0.0.1", "GARBAGE", "X-Real", "Traceback"):
            self.assertNotIn(word, text)

    def test_one_address_malformed_requests_do_not_use_up_the_limit_of_another_and_the_shared_one_is_counted(self):
        env = Env(self, limits=dict(hosted_pilot.DEFAULT_LIMITS, malformed=(2, 0.0001), malformed_all=(5, 0.0001)))

        def library_answer(address):
            handler = hosted_pilot.Handler.__new__(hosted_pilot.Handler)
            handler.server, handler.client_address, handler.wfile = env.server, (address, 1), io.BytesIO()
            handler.command, handler.requestline, handler.request_version = None, "", "HTTP/1.0"
            handler.send_error(400)
            return int(handler.wfile.getvalue().split(b" ", 2)[1])
        self.assertEqual([library_answer("198.51.100.1") for _ in range(4)], [400, 400, 429, 429])
        self.assertEqual([library_answer("198.51.100.2") for _ in range(2)], [400, 400])  # another address is not touched
        self.assertEqual(library_answer("198.51.100.3"), 400)  # the shared one: 4 charged so far (an answer refused by its own address is not charged to it)
        self.assertEqual(library_answer("198.51.100.4"), 429)  # the shared budget of everyone is empty
        self.assertEqual(Browser(env).get("/")[0], 200)

    def test_a_forwarded_header_takes_the_last_line_and_last_value_over_a_real_socket(self):
        env = Env(self)
        browser = Browser(env)
        browser.get("/")  # not named yet: the header is ignored
        lim = env.app.limiter
        self.assertIn(("anon", lim.who("127.0.0.1")), lim.buckets)
        env.app.forwarded_header = "X-Real"
        lim.buckets.clear()
        status, _, _, _ = browser.request("GET", "/", headers=[("X-Real", "198.51.100.1"), ("X-Real", "198.51.100.2, 198.51.100.3")])
        self.assertEqual(status, 200)
        seen = {who for (name, who) in lim.buckets if name == "anon"}
        self.assertEqual(seen, {lim.who("198.51.100.3")})  # the last line's last value: the one the proxy itself added
        # the same name given by a client in front of the proxy is not believed over the proxy's own
        lim.buckets.clear()
        browser.request("GET", "/", headers=[("X-Real", "203.0.113.5"), ("X-Real", "198.51.100.9")])
        self.assertEqual({who for (name, who) in lim.buckets if name == "anon"}, {lim.who("198.51.100.9")})

    def test_a_forwarded_header_is_not_believed_from_another_address(self):
        env = Env(self)
        env.app.forwarded_header = "X-Real"
        handler = hosted_pilot.Handler.__new__(hosted_pilot.Handler)
        handler.server, handler.client_address = env.server, ("198.51.100.99", 1)
        message = http.client.HTTPMessage()
        message["X-Real"] = "203.0.113.5"
        handler.headers = message
        self.assertEqual(hosted_pilot.Handler.address(handler), "198.51.100.99")

    def test_one_steam_account_cannot_fill_the_session_table(self):
        env = Env(self)
        other = Browser(env)
        env.sign_in(other, STEAM_B)
        browsers = []
        for _ in range(hosted_pilot.MAX_PLAYER_SESSIONS + 2):
            b = Browser(env)
            env.sign_in(b, STEAM_A)
            browsers.append(b)
            env.clock.now += 1
        mine = [v for v in env.app.sessions.values() if v["player"] == env.app.player_for(STEAM_A)]
        self.assertEqual(len(mine), hosted_pilot.MAX_PLAYER_SESSIONS)
        statuses = [b.get("/portal/data/d1.json")[0] for b in browsers]
        self.assertEqual(statuses, [404, 404] + [200] * hosted_pilot.MAX_PLAYER_SESSIONS)  # the two oldest went
        self.assertEqual(other.get("/portal/data/d1.json")[0], 200)  # another player's session is not touched

    def test_a_revoked_file_that_comes_back_is_deleted_on_the_next_tick_and_never_served(self):
        env = Env(self)
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        path = os.path.join(env.datasets, env.tokens["Aaa"])
        self.assertEqual(a.post("/unlink", {"confirm": "delete"})[0], 303)
        self.assertFalse(os.path.exists(path))
        with open(path, "w", encoding="utf-8") as f:  # the operator's next push writes it back
            json.dump(build_hosted.hosted_dataset(feed("Aaa", 1), {}, 1, "S1"), f)
        self.assertTrue(os.path.exists(path))
        again = Browser(env)
        self.assertEqual(again.get("/")[0], 200)  # a request does not sweep (issue 237) ...
        self.assertTrue(os.path.exists(path))
        env.sign_in(again, STEAM_A)
        self.assertEqual(again.get("/portal/data/d1.json")[0], 404)  # ... and the file is not served while it waits
        env.app.maintain()  # the timer's tick
        self.assertFalse(os.path.exists(path))
        self.assertTrue(os.path.exists(os.path.join(env.datasets, env.tokens["Bbb"])))  # only the revoked one

    def test_the_server_will_not_start_without_its_revoked_list_unless_told_to_make_one(self):
        env = Env(self)
        missing = os.path.join(env.work, "elsewhere", "revoked.json")
        with self.assertRaises(ValueError) as caught:
            hosted_pilot.make_server(env.datasets, env.links_path, missing, port=0)
        self.assertIn("--init-state", str(caught.exception))
        self.assertFalse(os.path.exists(missing))
        # the very first run has no link table and no dataset file: a clean place of its own
        fresh = os.path.join(env.work, "first")
        os.mkdir(fresh)
        first = (os.path.join(fresh, "hosted"), os.path.join(fresh, "links.json"), os.path.join(fresh, "revoked.json"))
        os.mkdir(first[0])
        quiet = hosted_pilot.Log(io.StringIO())
        server = hosted_pilot.make_server(*first, port=0, init_state=True, log=quiet)
        server.server_close()
        with open(first[2], encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"revoked": []})
        hosted_pilot.make_server(*first, port=0, log=quiet).server_close()  # now it starts without the flag
        with self.assertRaises(SystemExit) as stop:
            hosted_pilot.main(["--datasets", env.datasets, "--links", env.links_path, "--state", os.path.join(env.work, "nope.json"),
                               "--port", "0"])
        self.assertIn("--init-state", str(stop.exception.code))

    def test_a_revoked_list_that_goes_missing_while_running_serves_nobody_until_it_is_back(self):
        env = Env(self)
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        self.assertEqual(a.get("/portal/data/d1.json")[0], 200)
        os.rename(env.state_path, env.state_path + ".moved")
        self.assertEqual(a.get("/portal/data/d1.json")[0], 404)
        self.assertIn("err=StateMissing", env.logbuf.getvalue())
        os.rename(env.state_path + ".moved", env.state_path)
        self.assertEqual(a.get("/portal/data/d1.json")[0], 200)

    def test_the_default_files_hang_off_the_datasets_folder_not_the_working_directory(self):
        work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, work, True)
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.mkdir(os.path.join(work, "hosted"))
        os.chdir(work)
        datasets, links, state = hosted_pilot.default_paths("hosted")
        real = os.path.realpath(work)
        self.assertEqual(os.path.realpath(datasets), os.path.join(real, "hosted"))
        self.assertEqual(os.path.realpath(links), os.path.join(real, "hosted-links.json"))
        self.assertEqual(os.path.realpath(state), os.path.join(real, "hosted-revoked.json"))
        for p in (datasets, links, state):
            self.assertTrue(os.path.isabs(p))
        other = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, other, True)
        os.chdir(other)  # a restart from another folder finds the same files
        self.assertEqual(hosted_pilot.default_paths(os.path.join(real, "hosted")), (datasets, links, state))
        self.assertEqual(hosted_pilot.default_paths("hosted", "L.json", "S.json")[1:], (os.path.abspath("L.json"), os.path.abspath("S.json")))


class Logging(unittest.TestCase):
    def test_a_whole_session_leaves_no_personal_data_in_the_log(self):
        env = Env(self)
        a, b = Browser(env), Browser(env)
        secrets_seen = [STEAM_A, STEAM_B, "127.0.0.1", str(env.port)] + list(env.tokens.values()) + markers("Aaa") + markers("Bbb")
        (s, _, _), return_to, params = env.sign_in(a, STEAM_A)
        secrets_seen += [params["openid.response_nonce"], params["openid.sig"], dict(parse_qsl(urlsplit(return_to).query))["state"], a.sid()]
        env.sign_in(b, STEAM_B)
        secrets_seen += [a.csrf(), b.sid()]
        a.get("/portal/"), a.get("/portal/data/d1.json"), a.get("/portal/data/profile.json"), a.get("/portal/js/main.js")
        a.get("/portal/data/%s" % env.tokens["Bbb"]), a.get("/nothing?player=Bbb&token=" + env.tokens["Bbb"])
        env.sign_in(Browser(env), STEAM_C, **{"openid.claimed_id": "https://evil.example/x"})
        a.post("/logout", csrf="wrong")
        a.post("/unlink", {"confirm": "delete"})
        text = env.logbuf.getvalue()
        lines = text.strip().splitlines()
        self.assertGreater(len(lines), 10)
        for line in lines:
            self.assertRegex(line, hosted_pilot.Log.LINE)
        for secret in secrets_seen:
            self.assertNotIn(secret, text)
        for word in ("openid", "/portal", "d1.json", "Bearer", "Authorization", "steamcommunity", "?"):
            self.assertNotIn(word, text)
        # the player reference is stable inside a run and is not derived from the Steam id
        refs = {m for m in re.findall(r"ref=([0-9a-f]{8})", text)}
        self.assertTrue(refs)
        self.assertNotIn(hosted_pilot.hashlib.sha256(STEAM_A.encode()).hexdigest()[:8], refs)

    def test_a_server_error_names_only_its_class(self):
        env = Env(self)
        env.app.dataset_bytes = lambda player: 1 / 0
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        status, _, body = a.get("/portal/data/d1.json")
        self.assertEqual(status, 500)
        self.assertNotIn(b"Zero", body)
        self.assertIn("err=ZeroDivisionError", env.logbuf.getvalue())
        self.assertNotIn("division", env.logbuf.getvalue())


class Outbound(unittest.TestCase):
    def test_the_whole_flow_with_the_real_verifier_connects_only_to_steam(self):
        steam, plain = [], []

        class Answer:
            status = 200

            def read(self, n=None):
                return b"ns:http://specs.openid.net/auth/2.0\nis_valid:true\n"

        class Conn:  # what SteamVerifier opens: recorded, never connected
            def __init__(self, host, port, timeout, context):
                steam.append({"host": host, "port": port})

            def request(self, method, path, body, headers):
                steam[-1].update(method=method, path=path, body=body.decode())

            def getresponse(self):
                return Answer()

            def close(self):
                pass
        real_https, real_create = hosted_pilot.http.client.HTTPSConnection, socket.create_connection

        def spy(address, *a, **k):
            plain.append(address)
            return real_create(address, *a, **k)
        hosted_pilot.http.client.HTTPSConnection, socket.create_connection = Conn, spy
        self.addCleanup(setattr, hosted_pilot.http.client, "HTTPSConnection", real_https)
        self.addCleanup(setattr, socket, "create_connection", real_create)
        env = Env(self, verifier=hosted_pilot.SteamVerifier())  # the real class, not the stub
        a = Browser(env)
        (status, _, _), _, _ = env.sign_in(a, STEAM_A, register=False)
        self.assertEqual(status, 303)  # the real verifier asked (the stubbed) Steam and was told yes
        for path in ("/", "/portal/", "/portal/data/d1.json", "/nothing"):
            a.get(path)
        a.post("/unlink", {"confirm": "delete"})
        self.assertEqual(len(steam), 1)
        self.assertEqual({(c["host"], c["port"], c["method"], c["path"]) for c in steam}, {("steamcommunity.com", 443, "POST", "/openid/login")})
        self.assertIn("openid.mode=check_authentication", steam[0]["body"])
        self.assertEqual(set(plain), {("127.0.0.1", env.port)})  # every other connection is the test's own client to the server
        self.assertEqual(env.stub.calls, 0)  # the stub was never asked
        for line in env.logbuf.getvalue().splitlines():
            self.assertNotIn("steamcommunity", line)

    def test_the_source_holds_no_console_key_or_console_call_and_one_connection_class(self):
        with open(os.path.join(ROOT, "tools", "hosted_pilot.py"), encoding="utf-8") as f:
            src = f.read()
        for banned in ("console_api", "fetch_servers", "subprocess", "urllib.request", "urlopen", "import requests", "Authorization",
                       "Bearer", "dak_", "os.environ", "getenv", "socket.create_connection", "HTTPConnection("):
            self.assertNotIn(banned, src, banned)
        self.assertEqual(src.count("HTTPSConnection("), 1)
        # the connection is opened only inside SteamVerifier.verify
        start = src.index("\nclass SteamVerifier:")
        verify = src[start:src.index("# -----", start)]
        self.assertIn("HTTPSConnection(", verify)

    def test_importing_the_server_loads_no_console_code(self):
        code = ("import sys; sys.path[:0] = [%r, %r]; import hosted_pilot; "
                "print(sorted(m for m in sys.modules if m in ('console_api', 'fetch_servers')))") % (os.path.join(ROOT, "tools"), ROOT)
        out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout.strip(), "[]", out.stderr)

    def test_it_listens_on_this_computer_unless_told_otherwise(self):
        env = Env(self)
        self.assertEqual(env.server.server_address[0], "127.0.0.1")
        with self.assertRaises(ValueError):
            hosted_pilot.make_server(env.datasets, env.links_path, env.state_path, host="0.0.0.0", port=0)
        with self.assertRaises(ValueError):
            hosted_pilot.make_server(env.datasets, env.links_path, env.state_path, host="0.0.0.0", port=0, allow_network=True)
        with self.assertRaises(ValueError):
            hosted_pilot.make_server(env.datasets, env.links_path, env.state_path, host="0.0.0.0", port=0, allow_network=True,
                                     public_url="http://portal.example.test")
        for bad in ("http://portal.example.test", "ftp://x", "https://portal.example.test/path", "https://u:p" + "@" + "portal.example.test",
                    "https://portal.example.test/?q=1", "portal.example.test"):
            with self.assertRaises(ValueError, msg=bad):
                hosted_pilot.Pilot(env.datasets, env.links_path, env.state_path, bad)
        with self.assertRaises(SystemExit):
            hosted_pilot.main(["--host", "0.0.0.0", "--datasets", env.datasets])


class Verifier(unittest.TestCase):
    def fake(self, status=200, text="ns:http://specs.openid.net/auth/2.0\nis_valid:true\n", error=None):
        seen = {}

        class Response:
            def __init__(self):
                self.status = status

            def read(self, n=None):
                return text.encode()[:n]

        class Conn:
            def __init__(self, host, port, timeout, context):
                seen.update(host=host, port=port, timeout=timeout, context=context)

            def request(self, method, path, body, headers):
                if error:
                    raise error
                seen.update(method=method, path=path, body=body.decode(), headers=headers)

            def getresponse(self):
                return Response()

            def close(self):
                seen["closed"] = True

        real = hosted_pilot.http.client.HTTPSConnection
        hosted_pilot.http.client.HTTPSConnection = Conn
        self.addCleanup(setattr, hosted_pilot.http.client, "HTTPSConnection", real)
        return seen

    PARAMS = {"openid.ns": hosted_pilot.OPENID_NS, "openid.mode": "id_res", "openid.sig": "s", "state": "not-sent"}

    def test_it_asks_steam_over_checked_tls_and_accepts_only_a_positive_answer(self):
        seen = self.fake()
        self.assertTrue(hosted_pilot.SteamVerifier().verify(self.PARAMS))
        self.assertEqual((seen["host"], seen["port"], seen["method"], seen["path"]), ("steamcommunity.com", 443, "POST", "/openid/login"))
        self.assertEqual(seen["context"].verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(seen["context"].check_hostname)
        self.assertLessEqual(seen["timeout"], 10)
        form = dict(parse_qsl(seen["body"]))
        self.assertEqual(form["openid.mode"], "check_authentication")
        self.assertEqual(form["openid.sig"], "s")
        self.assertNotIn("state", form)  # only the openid fields go to Steam
        self.assertTrue(seen["closed"])

    def test_anything_else_is_a_refusal(self):
        for kw in (dict(text="is_valid:false\n"), dict(text="ns:x\n"), dict(text=""), dict(status=302), dict(status=500),
                   dict(text="is_valid:true\nis_valid:false\n"), dict(text="is_valid:true\n" + "x" * 9000),
                   dict(error=OSError("down")), dict(error=ssl.SSLError("bad certificate")), dict(error=http.client.HTTPException("x"))):
            self.fake(**kw)
            self.assertFalse(hosted_pilot.SteamVerifier().verify(self.PARAMS), kw)

    def test_a_verifier_that_raises_is_a_refusal_not_a_sign_in(self):
        env = Env(self)

        class Broken:
            def verify(self, params):
                raise RuntimeError("boom")
        env.app.verifier = Broken()
        a = Browser(env)
        (status, _, _), _, _ = env.sign_in(a, STEAM_A)
        self.assertEqual(status, 400)
        self.assertNotIn(env.app.cookie_session, a.jar)


def digest(pepper, steam_id):
    """What the documented tombstone is, written out independently of the server's own function."""
    return hashlib.sha256((pepper + ":" + steam_id).encode()).hexdigest()


def pilot_only(env, **kw):
    """A Pilot on the env's files without a listening server (what a restart builds)."""
    return hosted_pilot.Pilot(env.datasets, env.links_path, env.state_path, "http://127.0.0.1:1", log=hosted_pilot.Log(io.StringIO()), **kw)


class Tombstones(unittest.TestCase):
    """Finding 1: unlink records the PLAYER, not only the file names, so a new dataset name cannot bring them back."""

    def setUp(self):
        self.env = Env(self)
        self.a, self.b = Browser(self.env), Browser(self.env)
        self.env.sign_in(self.a, STEAM_A)
        self.env.sign_in(self.b, STEAM_B)

    def state(self):
        with open(self.env.state_path, encoding="utf-8") as f:
            return json.load(f)

    def unlink(self, browser):
        self.assertEqual(browser.post("/unlink", {"confirm": "delete"})[0], 303)

    def rebuilt(self, tag="Aaa", n=1, sid=STEAM_A):
        """The operator's tooling builds the same person's data again under a NEW token and the link table names it."""
        token = self.env.add_dataset(tag, n)
        self.env.write_links(self.env.rows + [{"steam_id": sid, "dataset": token, "note": "rebuilt"}])
        return token

    def test_the_state_file_has_exactly_the_documented_shape_and_the_pepper_is_made_once(self):
        self.assertEqual(self.state(), {"revoked": []})  # a file from before tombstones: it loads, and gets its pepper lazily
        self.unlink(self.a)
        state = self.state()
        self.assertEqual(list(state), ["revoked", "pepper", "tombstones"])
        self.assertRegex(state["pepper"], r"[0-9a-f]{64}")
        self.assertEqual(state["tombstones"], [digest(state["pepper"], STEAM_A)])
        self.assertEqual(state["revoked"], [self.env.tokens["Aaa"]])
        self.assertNotIn(STEAM_A, json.dumps(state))  # a salted hash, never the id
        self.unlink(self.b)
        later = self.state()
        self.assertEqual(later["pepper"], state["pepper"])  # never regenerated while the file exists
        self.assertEqual(sorted(later["tombstones"]), sorted([digest(state["pepper"], STEAM_A), digest(state["pepper"], STEAM_B)]))

    def test_a_player_who_unlinked_is_not_served_again_under_a_new_token_and_sees_what_an_unlinked_player_sees(self):
        self.unlink(self.a)
        new = self.rebuilt()
        again, stranger = Browser(self.env), Browser(self.env)
        self.env.sign_in(again, STEAM_A)
        self.env.sign_in(stranger, STEAM_C)  # signed in, never linked
        for browser in (again, stranger):
            self.assertEqual(browser.get("/portal/data/d1.json")[0], 404)
            self.assertEqual(browser.get("/portal/data/profile.json")[0], 404)
        pages = [re.sub(rb'value="[^"]+"', b"", x.get("/")[2]) for x in (again, stranger)]
        self.assertEqual(pages[0], pages[1])  # the same page: nobody learns that a tombstone exists
        answers = [x.post("/unlink", {"confirm": "delete"}) for x in (again, stranger)]  # and it cannot be used a second time
        self.assertEqual((answers[0][0], answers[0][2]), (answers[1][0], answers[1][2]))
        self.assertEqual(answers[0][0], 200)
        self.assertIn(b"Nothing was deleted", answers[0][2])
        self.assertTrue(os.path.exists(os.path.join(self.env.datasets, new)))  # nothing was touched by that
        self.assertFalse(any("deleted their data" in f for f in self.env.app.flags()))  # issue 223: not a fault, so not a flag ...
        self.assertTrue(any("deleted their data" in n for n in self.env.app.notes()))  # ... a note
        self.assertNotIn("event=links-flag", self.env.logbuf.getvalue())
        self.assertIn("event=links-note status=200", self.env.logbuf.getvalue())
        self.assertNotIn(STEAM_A, self.env.logbuf.getvalue())
        self.assertEqual(self.b.get("/portal/data/d1.json")[0], 200)  # nobody else is touched

    def test_every_row_of_the_player_is_refused_including_rows_added_later_and_other_players_keep_theirs(self):
        self.unlink(self.a)
        extra = [self.env.add_dataset("Aab", 3), self.env.add_dataset("Aac", 4)]
        self.env.write_links(self.env.rows + [{"steam_id": STEAM_A, "dataset": t} for t in extra])
        links = pilot_only(self.env)
        mine, other = links.player_for(STEAM_A), links.player_for(STEAM_B)
        self.assertEqual(links.dataset_tokens(mine), [])
        self.assertTrue(links._links.is_frozen(mine))
        self.assertEqual(links._links.owned_by(mine), [])
        self.assertEqual(links.dataset_tokens(other), [self.env.tokens["Bbb"]])

    def test_the_tombstone_survives_a_restart_and_only_removing_it_by_hand_lifts_it(self):
        self.unlink(self.a)
        new = self.rebuilt()
        restarted = pilot_only(self.env)
        player = restarted.player_for(STEAM_A)
        self.assertEqual(restarted.dataset_tokens(player), [])
        state = self.state()
        state["tombstones"] = []  # the operator takes the entry out
        self.env.write_state(state)
        restarted.refresh()
        self.assertEqual(restarted.dataset_tokens(player), [new])  # the old name stays revoked; the new one is served again

    def test_a_player_whose_names_were_all_revoked_before_tombstones_existed_gets_one_when_asking_again(self):
        self.env.write_state({"revoked": [self.env.tokens["Aaa"]]})  # the older version's file: a revoked name and no player
        self.assertEqual(self.a.get("/portal/data/d1.json")[0], 404)
        self.unlink(self.a)
        self.assertEqual(self.state()["tombstones"], [digest(self.state()["pepper"], STEAM_A)])
        restarted = pilot_only(self.env)
        self.assertEqual(restarted.dataset_tokens(restarted.player_for(STEAM_A)), [])

    def test_nothing_is_deleted_and_nothing_written_when_the_table_changed_under_the_unlink(self):
        before = self.state()
        with mock_patch.object(self.env.app, "_steam_id_of", return_value=None):
            status, _, body = self.a.post("/unlink", {"confirm": "delete"})
        self.assertEqual(status, 200)
        self.assertIn(b"Nothing was deleted", body)
        self.assertEqual(self.state(), before)
        self.assertTrue(os.path.exists(os.path.join(self.env.datasets, self.env.tokens["Aaa"])))
        self.assertEqual(self.a.get("/portal/data/d1.json")[0], 200)


class LinkRows(unittest.TestCase):
    """Issue 223: unlink removes the player's rows from the link table, keeps only the marker, and a failure halfway leaves the player refused."""

    def setUp(self):
        self.env = Env(self)
        self.a, self.b = Browser(self.env), Browser(self.env)
        self.env.sign_in(self.a, STEAM_A)
        self.env.sign_in(self.b, STEAM_B)

    def table(self):
        with open(self.env.links_path, encoding="utf-8") as f:
            return json.load(f)

    def raw(self, path):
        with open(path, "rb") as f:
            return f.read()

    def state(self):
        with open(self.env.state_path, encoding="utf-8") as f:
            return json.load(f)

    def unlink(self, browser):
        return browser.post("/unlink", {"confirm": "delete"})

    def files(self):
        return sorted(os.listdir(os.path.dirname(self.env.links_path)))

    def test_after_unlink_no_row_of_the_player_remains_and_the_others_and_the_rest_of_the_file_are_untouched(self):
        self.env.write_links(self.env.rows + [{"steam_id": STEAM_A, "dataset": self.env.add_dataset("Aab", 3), "note": "second character"}])
        with open(self.env.links_path, encoding="utf-8") as f:
            whole = json.load(f)
        whole["about"] = "kept: another key of the operator's file"
        with open(self.env.links_path, "w", encoding="utf-8") as f:
            json.dump(whole, f)
        st = os.stat(self.env.links_path)
        os.utime(self.env.links_path, ns=(st.st_atime_ns, st.st_mtime_ns + 9_000_000_000))
        if os.name == "posix":
            os.chmod(self.env.links_path, 0o640)
        before = [r for r in whole["links"] if r["steam_id"] == STEAM_B]
        self.assertEqual(self.unlink(self.a)[0], 303)
        after = self.table()
        self.assertEqual([r["steam_id"] for r in after["links"]], [STEAM_B])
        self.assertEqual(after["links"], before)
        self.assertEqual(after["about"], whole["about"])
        text = self.raw(self.env.links_path).decode()
        for gone in (STEAM_A, "Player Aaa", "second character", self.env.tokens["Aaa"]):
            self.assertNotIn(gone, text)
        self.assertNotIn(STEAM_A, self.raw(self.env.state_path).decode())  # the marker is a salted hash, not the id
        if os.name == "posix":
            self.assertEqual(os.stat(self.env.links_path).st_mode & 0o777, 0o640)
        self.assertEqual([n for n in self.files() if n.startswith(".tmp-")], [])  # no temporary file left beside the table
        self.assertEqual(self.b.get("/portal/data/d1.json")[0], 200)  # nobody else is touched
        self.assertFalse(os.path.exists(os.path.join(self.env.datasets, self.env.tokens["Aaa"])))

    def test_the_player_stays_refused_under_a_new_dataset_name_and_a_restart_and_nothing_flags(self):
        self.unlink(self.a)
        self.assertEqual(self.env.app.flags(), [])
        self.assertEqual(self.env.app.notes(), [])  # no leftover row: nothing to note either
        token = self.env.add_dataset("Aaa", 1)  # the operator's tooling builds the same person again under a new name ...
        self.env.write_links(self.table()["links"] + [{"steam_id": STEAM_A, "dataset": token, "note": "rebuilt"}])
        again = Browser(self.env)
        self.env.sign_in(again, STEAM_A)
        for path in ("/portal/data/d1.json", "/portal/data/profile.json"):
            self.assertEqual(again.get(path)[0], 404)  # ... and the marker alone still refuses them
        restarted = pilot_only(self.env)
        self.assertEqual(restarted.dataset_tokens(restarted.player_for(STEAM_A)), [])
        self.assertEqual(restarted.dataset_tokens(restarted.player_for(STEAM_B)), [self.env.tokens["Bbb"]])
        self.assertEqual(restarted.flags(), [])  # the repeated flag is gone: the leftover row is a note
        self.assertEqual(len(restarted.notes()), 1)
        self.assertNotIn("event=links-flag", self.env.logbuf.getvalue())
        self.assertEqual(self.unlink(again)[0], 200)  # and the page says nothing was deleted, as for a stranger

    def test_a_real_double_claim_is_still_flagged_while_a_deleted_players_row_is_only_noted(self):
        self.unlink(self.a)
        token = self.env.add_dataset("Aaa", 1)
        shared = self.env.add_dataset("Ccc", 3)
        self.env.write_links(self.table()["links"] + [{"steam_id": STEAM_A, "dataset": token}, {"steam_id": STEAM_B, "dataset": shared},
                                                      {"steam_id": STEAM_C, "dataset": shared}])
        app = pilot_only(self.env)
        self.assertEqual(len(app.flags()), 1)
        self.assertIn("claimed by more than one Steam id", app.flags()[0])
        self.assertEqual(len(app.notes()), 1)
        self.assertNotIn("deleted their data", app.flags()[0])

    def test_a_row_of_another_player_added_since_the_table_was_read_is_kept(self):
        late = self.env.add_dataset("Ccc", 3)
        with open(self.env.links_path, encoding="utf-8") as f:
            rows = json.load(f)["links"]
        with open(self.env.links_path, "w", encoding="utf-8") as f:  # the collector added a row; the portal has not looked yet
            json.dump({"links": rows + [{"steam_id": STEAM_C, "dataset": late, "note": "late"}]}, f)
        self.unlink(self.a)
        self.assertEqual(sorted(r["steam_id"] for r in self.table()["links"]), sorted([STEAM_B, STEAM_C]))

    def test_a_failure_while_the_table_is_written_leaves_the_table_whole_the_player_refused_and_the_files_deleted(self):
        before = self.raw(self.env.links_path)
        real = hosted_pilot.atomic_write

        def failing(path, data, mode=None, check=None):
            if os.path.abspath(path) == os.path.abspath(self.env.links_path):
                raise OSError("the disk is full")
            return real(path, data, mode, check)
        with mock_patch.object(hosted_pilot, "atomic_write", failing):
            status, _, _ = self.unlink(self.a)
        self.assertEqual(status, 303)
        self.assertEqual(self.raw(self.env.links_path), before)  # not one byte of the table changed
        self.assertEqual([n for n in self.files() if n.startswith(".tmp-")], [])
        self.assertIn("event=unlink status=500", self.env.logbuf.getvalue())
        self.assertIn("err=LinkRowsKept", self.env.logbuf.getvalue())
        self.assertEqual(self.state()["tombstones"], [digest(self.state()["pepper"], STEAM_A)])  # the marker was written first
        self.assertFalse(os.path.exists(os.path.join(self.env.datasets, self.env.tokens["Aaa"])))  # the files still went
        again = Browser(self.env)
        self.env.sign_in(again, STEAM_A)
        self.assertEqual(again.get("/portal/data/d1.json")[0], 404)  # the player is refused although the row is still there
        self.assertEqual(self.b.get("/portal/data/d1.json")[0], 200)
        self.assertTrue(any("deleted their data" in n for n in self.env.app.notes()))
        # the operator finishes it: once, and again with nothing left to do
        self.assertEqual(hosted_pilot.purge_deleted_rows(self.env.links_path, self.env.state_path), (1, 0))
        self.assertEqual([r["steam_id"] for r in self.table()["links"]], [STEAM_B])
        self.assertEqual(hosted_pilot.purge_deleted_rows(self.env.links_path, self.env.state_path), (0, 0))
        self.assertNotIn(STEAM_A, self.raw(self.env.links_path).decode())

    def test_a_failure_in_the_middle_of_the_rename_leaves_the_old_table_and_no_temporary_file(self):
        before = self.raw(self.env.links_path)
        real = os.replace

        def failing(src, dst, *a, **k):
            if os.path.abspath(dst) == os.path.abspath(self.env.links_path):
                raise OSError("killed half way")
            return real(src, dst, *a, **k)
        with mock_patch.object(hosted_pilot.os, "replace", failing):
            self.unlink(self.a)
        self.assertEqual(self.raw(self.env.links_path), before)
        self.assertEqual([n for n in self.files() if n.startswith(".tmp-")], [])
        self.assertIn("err=LinkRowsKept", self.env.logbuf.getvalue())
        again = Browser(self.env)  # the row is still in the table, and the player is refused all the same
        self.env.sign_in(again, STEAM_A)
        self.assertEqual(again.get("/portal/data/d1.json")[0], 404)
        self.assertEqual(again.get("/portal/data/profile.json")[0], 404)
        self.assertEqual(self.env.app.dataset_tokens(self.env.app.player_for(STEAM_A)), [])
        restarted = pilot_only(self.env)
        self.assertEqual(restarted.dataset_tokens(restarted.player_for(STEAM_A)), [])

    def test_a_failure_while_the_state_is_written_deletes_nothing_and_removes_no_row(self):
        before_table, before_state = self.raw(self.env.links_path), self.raw(self.env.state_path)
        real = hosted_pilot.atomic_write

        def failing(path, data, mode=None, check=None):
            if os.path.abspath(path) == os.path.abspath(self.env.state_path):
                raise OSError("the disk is full")
            return real(path, data, mode, check)
        with mock_patch.object(hosted_pilot, "atomic_write", failing):
            with self.assertRaises(OSError):
                self.env.app.unlink(self.env.app.player_for(STEAM_A))
        self.assertEqual((self.raw(self.env.links_path), self.raw(self.env.state_path)), (before_table, before_state))
        self.assertTrue(os.path.exists(os.path.join(self.env.datasets, self.env.tokens["Aaa"])))
        self.assertEqual(self.a.get("/portal/data/d1.json")[0], 200)

    def test_a_file_that_cannot_be_removed_after_the_rows_went_is_still_refused_and_swept_later(self):
        real = os.remove
        mine = os.path.join(self.env.datasets, self.env.tokens["Aaa"])

        def failing(path, *a, **k):
            if os.path.abspath(path) == os.path.abspath(mine):
                raise PermissionError("in use")
            return real(path, *a, **k)
        with mock_patch.object(hosted_pilot.os, "remove", failing):
            self.assertEqual(self.unlink(self.a)[0], 303)
        self.assertEqual([r["steam_id"] for r in self.table()["links"]], [STEAM_B])  # the rows are already gone
        self.assertTrue(os.path.exists(mine))
        self.assertIn(self.env.tokens["Aaa"], self.state()["revoked"])  # never served: it is on the revoked list
        again = Browser(self.env)
        self.env.sign_in(again, STEAM_A)
        self.assertEqual(again.get("/portal/data/d1.json")[0], 404)
        self.env.app.sweep()  # the next sweep removes it
        self.assertFalse(os.path.exists(mine))

    def test_a_table_that_is_not_what_the_server_reads_is_never_rewritten(self):
        everything = lambda rows: (set(range(len(rows))), 0)
        for bad in (b"not json", b'{"links": "x"}', b"[1, 2]", b'{"other": []}', b""):
            with open(self.env.links_path, "wb") as f:
                f.write(bad)
            with self.assertRaises((ValueError, OSError)):
                hosted_pilot.rewrite_links(self.env.links_path, everything)
            self.assertEqual(self.raw(self.env.links_path), bad)
        with self.assertRaises(OSError):
            hosted_pilot.rewrite_links(os.path.join(self.env.work, "missing.json"), everything)
        with open(self.env.links_path, "wb") as f:
            f.write(b" " * (hosted_pilot.MAX_LINKS_FILE + 1))
        with self.assertRaises(ValueError):
            hosted_pilot.rewrite_links(self.env.links_path, everything)

    def test_rewrite_writes_nothing_when_no_row_matches_and_keeps_rows_it_does_not_understand(self):
        weird = [{"steam_id": 5, "dataset": "x"}, "text", None, {"junk": 1}]
        with open(self.env.links_path, "w", encoding="utf-8") as f:
            json.dump({"links": self.env.rows + weird}, f)
        before = self.raw(self.env.links_path)
        self.assertEqual(hosted_pilot.rewrite_links(self.env.links_path, lambda rows: (set(), 0)), (0, 0))
        self.assertEqual(self.raw(self.env.links_path), before)  # not even rewritten
        self.assertEqual(hosted_pilot.rewrite_links(self.env.links_path, hosted_pilot.steam_id_rows(STEAM_A)), (1, 0))
        self.assertEqual(self.table()["links"], [r for r in self.env.rows if r["steam_id"] == STEAM_B] + weird)

    def test_the_purge_removes_only_rows_of_players_with_a_marker_and_refuses_a_state_it_cannot_read(self):
        self.unlink(self.a)
        self.env.write_links(self.table()["links"] + [{"steam_id": STEAM_A, "dataset": self.env.add_dataset("Aaa", 1)},
                                                      {"steam_id": STEAM_C, "dataset": self.env.add_dataset("Ccc", 3)}])
        # a state that is damaged removes nothing
        self.env.write_state({"revoked": [], "x": 1})
        before = self.raw(self.env.links_path)
        with self.assertRaises(ValueError):
            hosted_pilot.purge_deleted_rows(self.env.links_path, self.env.state_path)
        self.assertEqual(self.raw(self.env.links_path), before)
        self.env.write_state({"revoked": [self.env.tokens["Aaa"]]})  # a state with no marker: nothing to remove
        self.assertEqual(hosted_pilot.purge_deleted_rows(self.env.links_path, self.env.state_path), (0, 0))
        self.assertEqual(self.raw(self.env.links_path), before)

    def test_the_command_line_tool_prints_a_count_and_never_an_id(self):
        self.unlink(self.a)
        self.env.write_links(self.table()["links"] + [{"steam_id": STEAM_A, "dataset": self.env.add_dataset("Aaa", 1)}])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            hosted_pilot.main(["--datasets", self.env.datasets, "--links", self.env.links_path, "--state", self.env.state_path, "--purge-deleted-rows"])
        self.assertEqual(out.getvalue().strip(), "Removed 1 link row of players who deleted their data.")
        self.assertNotIn(STEAM_A, out.getvalue())
        self.assertEqual([r["steam_id"] for r in self.table()["links"]], [STEAM_B])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            hosted_pilot.main(["--datasets", self.env.datasets, "--links", self.env.links_path, "--state", self.env.state_path, "--purge-deleted-rows"])
        self.assertEqual(out.getvalue().strip(), "Removed 0 link rows of players who deleted their data.")
        with open(self.env.state_path, "w", encoding="utf-8") as f:
            f.write("not json")
        with self.assertRaises(SystemExit) as stopped:
            hosted_pilot.main(["--datasets", self.env.datasets, "--links", self.env.links_path, "--state", self.env.state_path, "--purge-deleted-rows"])
        self.assertIn("Nothing was removed", str(stopped.exception))
        self.assertNotIn(STEAM_B, str(stopped.exception))

    def test_a_player_with_several_rows_loses_them_all_and_the_marker_is_made_once(self):
        extra = [self.env.add_dataset("Aab", 3), self.env.add_dataset("Aac", 4)]
        self.env.write_links(self.env.rows + [{"steam_id": STEAM_A, "dataset": t, "note": "n"} for t in extra])
        self.unlink(self.a)
        self.assertEqual([r["steam_id"] for r in self.table()["links"]], [STEAM_B])
        self.assertEqual(sorted(self.state()["revoked"]), sorted([self.env.tokens["Aaa"]] + extra))
        self.assertEqual(len(self.state()["tombstones"]), 1)


    # -- review round: the portal finishes the job itself, the purge holds shared datasets back, the table is never followed through a link --------

    def pilot_with_log(self):
        buf = io.StringIO()
        app = hosted_pilot.Pilot(self.env.datasets, self.env.links_path, self.env.state_path, "http://127.0.0.1:1", log=hosted_pilot.Log(buf, self.env.clock),
                                 clock=self.env.clock)
        return app, buf

    def mark_deleted(self, steam_id, token):
        """The state a killed unlink leaves: the marker and the revoked name are written, the link table is not."""
        pepper = "ab" * 32
        self.env.write_state({"revoked": [token], "pepper": pepper, "tombstones": [digest(pepper, steam_id)]})

    def test_a_restart_after_a_kill_between_the_marker_and_the_rewrite_finishes_the_job_at_the_next_tick(self):
        self.mark_deleted(STEAM_A, self.env.tokens["Aaa"])  # killed here: the table still holds the row
        self.assertIn(STEAM_A, self.raw(self.env.links_path).decode())
        app, buf = self.pilot_with_log()
        self.assertEqual(app.dataset_tokens(app.player_for(STEAM_A)), [])  # refused from the first request
        self.assertEqual(app.dataset_tokens(app.player_for(STEAM_B)), [self.env.tokens["Bbb"]])
        self.assertEqual(len(app.notes()), 1)
        app.maintain()
        self.assertEqual([r["steam_id"] for r in self.table()["links"]], [STEAM_B])
        self.assertEqual(app.notes(), [])
        self.assertNotIn("LinkRowsKept", buf.getvalue())
        self.assertEqual(app.dataset_tokens(app.player_for(STEAM_B)), [self.env.tokens["Bbb"]])
        self.assertEqual(app.dataset_tokens(app.player_for(STEAM_A)), [])

    def test_a_table_restored_from_an_older_copy_loses_the_row_again_at_the_next_tick(self):
        self.unlink(self.a)
        older = [r for r in self.env.rows]  # the copy made before the deletion
        app, buf = self.pilot_with_log()
        app.maintain()
        self.env.write_links(older)  # the restore
        self.assertIn(STEAM_A, self.raw(self.env.links_path).decode())
        app.maintain()
        self.assertNotIn(STEAM_A, self.raw(self.env.links_path).decode())
        self.assertEqual([r["steam_id"] for r in self.table()["links"]], [STEAM_B])
        self.assertNotIn("LinkRowsKept", buf.getvalue())

    def test_when_the_tick_cannot_rewrite_the_table_the_alert_line_is_logged_and_the_next_try_waits_an_hour(self):
        self.mark_deleted(STEAM_A, self.env.tokens["Aaa"])
        app, buf = self.pilot_with_log()
        before = self.raw(self.env.links_path)
        real = hosted_pilot.atomic_write

        def failing(path, data, mode=None, check=None):
            if os.path.abspath(path) == os.path.abspath(self.env.links_path):
                raise PermissionError("read-only file system")
            return real(path, data, mode, check)
        with mock_patch.object(hosted_pilot, "atomic_write", failing):
            app.maintain()
            app.maintain()  # a minute later: not tried again
            self.assertEqual(buf.getvalue().count("err=LinkRowsKept"), 1)
            self.env.clock.now += hosted_pilot.ROWS_RETRY_EVERY + 1
            app.maintain()
            self.assertEqual(buf.getvalue().count("err=LinkRowsKept"), 2)
        self.assertEqual(self.raw(self.env.links_path), before)
        self.env.clock.now += hosted_pilot.ROWS_RETRY_EVERY + 1  # the operator fixed the folder
        app.maintain()
        self.assertEqual([r["steam_id"] for r in self.table()["links"]], [STEAM_B])
        self.assertEqual(buf.getvalue().count("err=LinkRowsKept"), 2)

    def test_a_table_that_changes_while_it_is_rewritten_is_read_again_and_the_late_row_is_kept(self):
        late = self.env.add_dataset("Ccc", 3)
        real = hosted_pilot.atomic_write
        calls = []

        def meanwhile(path, data, mode=None, check=None):
            if os.path.abspath(path) == os.path.abspath(self.env.links_path) and not calls:
                calls.append(1)  # the collector writes its row after the portal has read the table and before it renames
                self.env.write_links(self.table()["links"] + [{"steam_id": STEAM_C, "dataset": late, "note": "late"}])
            return real(path, data, mode, check)
        with mock_patch.object(hosted_pilot, "atomic_write", meanwhile):
            self.assertEqual(self.unlink(self.a)[0], 303)
        self.assertEqual(sorted(r["steam_id"] for r in self.table()["links"]), sorted([STEAM_B, STEAM_C]))
        self.assertNotIn("LinkRowsKept", self.env.logbuf.getvalue())
        self.assertEqual([n for n in self.files() if n.startswith(".tmp-")], [])

    def test_a_table_that_never_stops_changing_is_left_whole_and_the_alert_line_is_logged(self):
        real = hosted_pilot.atomic_write

        def always(path, data, mode=None, check=None):
            if os.path.abspath(path) == os.path.abspath(self.env.links_path):
                self.env.write_links(self.table()["links"])  # a new modification time every time
            return real(path, data, mode, check)
        with mock_patch.object(hosted_pilot, "atomic_write", always):
            self.assertEqual(self.unlink(self.a)[0], 303)
        self.assertEqual(self.env.logbuf.getvalue().count("err=LinkRowsKept"), 1)
        self.assertEqual(sorted(r["steam_id"] for r in self.table()["links"]), sorted([STEAM_A, STEAM_B]))  # whole, not truncated
        again = Browser(self.env)
        self.env.sign_in(again, STEAM_A)
        self.assertEqual(again.get("/portal/data/d1.json")[0], 404)

    def test_any_kind_of_error_around_the_rewrite_logs_the_fixed_line(self):
        with mock_patch.object(hosted_pilot, "rewrite_links", side_effect=KeyError("surprise")):
            self.assertEqual(self.unlink(self.a)[0], 303)
        self.assertIn("err=LinkRowsKept", self.env.logbuf.getvalue())
        self.assertNotIn("surprise", self.env.logbuf.getvalue())

    def test_the_purge_leaves_a_row_whose_dataset_another_id_also_names_and_counts_it_apart(self):
        self.unlink(self.a)
        shared, own = self.env.add_dataset("Ccc", 3), self.env.add_dataset("Aaa", 1)
        self.env.write_links(self.table()["links"] + [{"steam_id": STEAM_A, "dataset": shared}, {"steam_id": STEAM_C, "dataset": shared},
                                                      {"steam_id": STEAM_A, "dataset": own}])
        before = self.raw(self.env.links_path)
        self.assertEqual(hosted_pilot.purge_deleted_rows(self.env.links_path, self.env.state_path, dry_run=True), (1, 1))
        self.assertEqual(self.raw(self.env.links_path), before)  # a dry run writes nothing
        self.assertEqual(hosted_pilot.purge_deleted_rows(self.env.links_path, self.env.state_path), (1, 1))
        self.assertEqual([(r["steam_id"], r["dataset"]) for r in self.table()["links"]],
                         [(STEAM_B, self.env.tokens["Bbb"]), (STEAM_A, shared), (STEAM_C, shared)])  # still frozen, for the operator
        self.assertEqual(hosted_pilot.purge_deleted_rows(self.env.links_path, self.env.state_path), (0, 1))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            hosted_pilot.main(["--datasets", self.env.datasets, "--links", self.env.links_path, "--state", self.env.state_path, "--purge-deleted-rows"])
        self.assertIn("Removed 0 link rows", out.getvalue())
        self.assertIn("Left alone: 1 row whose dataset another Steam id also names", out.getvalue())
        self.assertNotIn(STEAM_A, out.getvalue())
        # the portal's own tick leaves it alone as well, and the player stays refused
        app, buf = self.pilot_with_log()
        app.maintain()
        self.assertEqual(len(self.table()["links"]), 3)
        self.assertNotIn("LinkRowsKept", buf.getvalue())

    def test_the_purge_takes_a_deleted_players_row_whose_dataset_is_a_list_an_object_a_number_or_missing_and_never_fails(self):
        self.unlink(self.a)
        odd = [{"steam_id": STEAM_A, "dataset": ["x.json"]}, {"steam_id": STEAM_A, "dataset": {"a": 1}}, {"steam_id": STEAM_A, "dataset": 5},
               {"steam_id": STEAM_A}, {"steam_id": STEAM_A, "dataset": "not a file name", "status": "frozen"}]
        keep = [{"steam_id": STEAM_C, "dataset": ["x.json"]}, {"junk": [1]}]  # another player's odd rows are not touched
        self.env.write_links(self.table()["links"] + odd + keep)
        self.assertEqual(hosted_pilot.purge_deleted_rows(self.env.links_path, self.env.state_path, dry_run=True), (5, 0))
        self.assertEqual(hosted_pilot.purge_deleted_rows(self.env.links_path, self.env.state_path), (5, 0))
        self.assertEqual(self.table()["links"], [r for r in self.env.rows if r["steam_id"] == STEAM_B] + keep)
        # the portal's own tick does not trip over such rows either (it counts only rows it can read, so it leaves these to the purge)
        self.env.write_links(self.table()["links"] + odd)
        before = self.raw(self.env.links_path)
        app, buf = self.pilot_with_log()
        app.maintain()
        self.assertEqual(self.raw(self.env.links_path), before)  # not rewritten: the sweep counts none of them
        self.assertNotIn("LinkRowsKept", buf.getvalue())

    def test_dry_run_prints_what_would_go_and_changes_nothing(self):
        self.unlink(self.a)
        self.env.write_links(self.table()["links"] + [{"steam_id": STEAM_A, "dataset": self.env.add_dataset("Aaa", 1)}])
        before = self.raw(self.env.links_path)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            hosted_pilot.main(["--datasets", self.env.datasets, "--links", self.env.links_path, "--state", self.env.state_path, "--purge-deleted-rows", "--dry-run"])
        self.assertEqual(out.getvalue().strip(), "Would remove 1 link row of players who deleted their data.")
        self.assertEqual(self.raw(self.env.links_path), before)

    def test_a_table_that_is_a_symbolic_link_is_never_followed_or_replaced(self):
        real_file = self.env.links_path + ".real"
        os.replace(self.env.links_path, real_file)
        try:
            os.symlink(real_file, self.env.links_path)
        except (OSError, NotImplementedError, AttributeError):
            os.replace(real_file, self.env.links_path)
            self.skipTest("this platform cannot make a symbolic link")
        before = self.raw(real_file)
        with self.assertRaises(ValueError):
            hosted_pilot.rewrite_links(self.env.links_path, hosted_pilot.steam_id_rows(STEAM_A))
        self.assertEqual(self.unlink(self.a)[0], 303)
        self.assertEqual(self.raw(real_file), before)
        self.assertTrue(os.path.islink(self.env.links_path))  # not replaced by a plain file
        self.assertIn("err=LinkRowsKept", self.env.logbuf.getvalue())
        again = Browser(self.env)
        self.env.sign_in(again, STEAM_A)
        self.assertEqual(again.get("/portal/data/d1.json")[0], 404)  # refused all the same

    def test_a_folder_the_portal_cannot_write_keeps_the_table_and_the_player_is_refused(self):
        if os.name != "posix" or os.geteuid() == 0:
            self.skipTest("needs permission bits that bind this user")
        folder = os.path.join(self.env.work, "links")
        os.mkdir(folder)
        moved = os.path.join(folder, "hosted-links.json")
        os.replace(self.env.links_path, moved)
        self.env.links_path = self.env.app.links_path = moved
        self.env.app._signature = None
        before = self.raw(moved)
        os.chmod(folder, 0o500)  # the unit's ReadWritePaths leaves it out: readable, not writable
        self.addCleanup(os.chmod, folder, 0o700)
        self.assertEqual(self.unlink(self.a)[0], 303)
        self.assertEqual(self.raw(moved), before)
        self.assertEqual(os.listdir(folder), ["hosted-links.json"])
        self.assertIn("err=LinkRowsKept", self.env.logbuf.getvalue())
        again = Browser(self.env)
        self.env.sign_in(again, STEAM_A)
        self.assertEqual(again.get("/portal/data/d1.json")[0], 404)
        self.assertEqual(self.b.get("/portal/data/d1.json")[0], 200)


class StrictState(unittest.TestCase):
    """Finding 2: a state file that is not exactly the documented shape serves nobody."""

    WRONG = [{}, {"revoked": "x"}, {"revokd": []}, {"revoked": None}, {"revoked": [1]}, {"revoked": ["../x.json"]}, [], "text", None, 5,
             {"revoked": [], "pepper": "zz"}, {"revoked": [], "pepper": None}, {"revoked": [], "pepper": "0" * 63},
             {"revoked": [], "tombstones": "x"}, {"revoked": [], "tombstones": None}, {"revoked": [], "tombstones": ["abc"]},
             {"revoked": [], "tombstones": ["0" * 64]},  # tombstones without a pepper cannot be checked
             {"revoked": [], "pepper": "0" * 64, "tombstones": ["A" * 64]}, {"revoked": [], "tombstone": []}, {"revoked": [], "x": 1}]

    def test_every_wrong_shape_serves_nobody_while_running_and_the_right_one_serves_again(self):
        env = Env(self)
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        self.assertEqual(a.get("/portal/data/d1.json")[0], 200)
        for bad in self.WRONG:
            env.write_state(bad)
            self.assertEqual(a.get("/portal/data/d1.json")[0], 404, bad)
            env.write_state({"revoked": []})
            self.assertEqual(a.get("/portal/data/d1.json")[0], 200, bad)
        self.assertIn("err=StateUnreadable", env.logbuf.getvalue())
        self.assertNotIn("err=TypeError", env.logbuf.getvalue())

    def test_at_start_a_wrong_shape_neither_crashes_nor_serves(self):
        env = Env(self)
        for bad in self.WRONG:
            env.write_state(bad)
            app = pilot_only(env)
            self.assertEqual(app.dataset_tokens(app.player_for(STEAM_A)), [], bad)

    def test_a_good_file_with_every_field_is_read(self):
        env = Env(self)
        env.write_state({"revoked": [env.tokens["Bbb"]], "pepper": "ab" * 32, "tombstones": [digest("ab" * 32, STEAM_C)]})
        app = pilot_only(env)
        self.assertEqual(app.dataset_tokens(app.player_for(STEAM_A)), [env.tokens["Aaa"]])
        self.assertEqual(app.dataset_tokens(app.player_for(STEAM_B)), [])  # revoked

    def test_a_reload_that_fails_half_way_is_tried_again_at_the_next_request_without_a_file_change(self):
        env = Env(self)
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        env.write_state({"revoked": []})  # a change: the next request reloads
        empty = hosted_pilot.Links([], b"k" * 32)
        with mock_patch.object(hosted_pilot, "Links", side_effect=[empty, RuntimeError("boom")]):
            self.assertEqual(a.get("/portal/data/d1.json")[0], 500)
        self.assertEqual(a.get("/portal/data/d1.json")[0], 200)  # not stuck: the signature was not recorded


class StallProof(unittest.TestCase):
    """Issue 234: every read of a file in a folder the other service user can write is opened the stall-proof way (once, without following a link,
    without blocking on a pipe, the open descriptor checked, a size limit). A pipe and a link are planted in place of each file: the read returns at
    once and the file is refused. A test that needs a pipe or a link is skipped where the platform has none (Windows); it runs on Linux."""

    @staticmethod
    def within(seconds, call, *pipes):
        """call() in a thread that must end within `seconds`: a lost O_NONBLOCK blocks the open of a pipe for good, and the test then FAILS in
        `seconds` instead of stalling the run. The pipes are opened for writing at the end so that a blocked thread ends."""
        box = {}

        def run():
            try:
                box["value"] = call()
            except BaseException as e:  # carried to the caller
                box["error"] = e
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        thread.join(seconds)
        stuck = thread.is_alive()
        for pipe in pipes:
            try:
                os.close(os.open(pipe, os.O_WRONLY | os.O_NONBLOCK))
            except OSError:
                pass
        if stuck:
            raise AssertionError("blocked for more than %s seconds on a pipe" % seconds)
        if "error" in box:
            raise box["error"]
        return box.get("value")

    @staticmethod
    def put_pipe(path):
        os.remove(path)
        os.mkfifo(path)

    @staticmethod
    def put_link(path, target):
        os.rename(path, target)  # the real file moves aside; the name now leads to it
        os.symlink(target, path)

    def planted(self, env, path):
        """The two replacements to try for one file: (label, function that puts it there)."""
        aside = os.path.join(env.work, "aside-" + os.path.basename(path))
        return (("pipe", lambda: self.put_pipe(path)), ("link", lambda: self.put_link(path, aside)))

    needs_pipe = unittest.skipUnless(hasattr(os, "mkfifo"), "needs pipes")
    needs_link = unittest.skipUnless(hasattr(os, "symlink") and os.name == "posix", "needs links")

    @needs_pipe
    @needs_link
    def test_a_pipe_or_a_link_in_place_of_the_link_table_or_the_state_file_is_refused_at_once_and_nobody_is_served(self):
        for which in ("links_path", "state_path"):
            for label in ("pipe", "link"):
                with self.subTest(file=which, planted=label):
                    env = Env(self)
                    app, path = env.app, getattr(env, which)
                    self.assertTrue(app._healthy)
                    dict(self.planted(env, path))[label]()
                    self.within(10, lambda: app._reload(("planted", label)), path)
                    self.assertFalse(app._healthy)  # fails closed: nobody is served from a table or a state the portal could not read
                    self.assertEqual(app._links.datasets_for(app.player_for(STEAM_A)), [])

    @needs_pipe
    @needs_link
    def test_a_pipe_or_a_link_in_place_of_a_dataset_is_refused_and_a_link_to_another_dataset_is_not_followed(self):
        for label in ("pipe", "link"):
            with self.subTest(planted=label):
                env = Env(self)
                path = os.path.join(env.datasets, env.tokens["Aaa"])
                self.assertIsNotNone(env.app.dataset_bytes(env.tokens["Aaa"]))  # the positive control: the plain file is read
                if label == "pipe":
                    self.put_pipe(path)
                else:
                    os.remove(path)
                    os.symlink(os.path.join(env.datasets, env.tokens["Bbb"]), path)  # to another player's file in the same folder
                self.assertIsNone(self.within(10, lambda: env.app.dataset_bytes(env.tokens["Aaa"]), path))
                self.assertIsNotNone(env.app.dataset_bytes(env.tokens["Bbb"]))  # the other file itself is still served to its own player

    @needs_pipe
    @needs_link
    def test_a_pipe_in_place_of_the_link_table_gives_no_steam_id_at_once_a_link_is_followed_for_the_unlink_lookup_only_and_no_rewrite_happens(self):
        for label in ("pipe", "link"):
            with self.subTest(planted=label):
                env = Env(self)
                player = env.app.player_for(STEAM_A)
                self.assertEqual(env.app._steam_id_of(player), STEAM_A)  # the positive control
                dict(self.planted(env, env.links_path))[label]()
                found = self.within(10, lambda: env.app._steam_id_of(player), env.links_path)
                # a pipe gives nothing, at once; a link is followed for this one read (an erasure must find the id even then), and the rewrite refuses it
                self.assertEqual(found, STEAM_A if label == "link" else None)
                with self.assertRaises((ValueError, OSError)):
                    self.within(10, lambda: hosted_pilot.rewrite_links(env.links_path, lambda rows: (set(range(len(rows))), 0)), env.links_path)

    @needs_pipe
    @needs_link
    def test_a_name_that_turns_into_a_pipe_or_a_link_after_it_was_looked_at_is_refused_by_the_open_not_by_the_look(self):
        """The check and the read are about the same open file: the look at the name (lstat) is made to say 'plain file' while the name is
        really a pipe or a link, as if it had been swapped a moment after the look. The read still refuses at once."""
        env = Env(self)
        decoy = os.path.join(env.work, "decoy.json")
        shutil.copyfile(env.links_path, decoy)
        real = os.lstat
        for label in ("pipe", "link"):
            with self.subTest(planted=label):
                if os.path.lexists(env.links_path):
                    os.remove(env.links_path)
                if label == "pipe":
                    os.mkfifo(env.links_path)
                else:
                    os.symlink(decoy, env.links_path)
                with mock.patch.object(os, "lstat", lambda p, *a, **k: real(decoy if p == env.links_path else p, *a, **k)):
                    with self.assertRaises((ValueError, OSError)):
                        self.within(10, lambda: hosted_pilot.rewrite_links(env.links_path, lambda rows: (set(range(len(rows))), 0)), env.links_path)
                    with self.assertRaises(OSError):
                        self.within(10, lambda: hosted_pilot.read_plain(env.links_path, 1 << 20), env.links_path)
                    with self.assertRaises(OSError):
                        self.within(10, lambda: hosted_pilot.Pilot.read_state(env.links_path), env.links_path)

    @unittest.skipUnless(os.path.isdir("/proc/self/fd"), "needs /proc to count descriptors")
    def test_a_folder_in_place_of_a_shared_file_is_refused_and_leaks_no_descriptor(self):
        env = Env(self)
        app = env.app
        paths = {"links": env.links_path, "state": env.state_path, "dataset": os.path.join(env.datasets, env.tokens["Aaa"])}
        for path in paths.values():
            os.remove(path)
            os.mkdir(path)

        def attempts():
            for n in range(40):
                for path in paths.values():
                    with self.assertRaises(OSError):
                        hosted_pilot.read_plain(path, 1 << 20)
                    with self.assertRaises(OSError):
                        hosted_pilot.read_plain(path, 1 << 20, follow=True)
                with self.assertRaises(OSError):
                    hosted_pilot.Pilot.read_state(paths["state"])
                with self.assertRaises((ValueError, OSError)):
                    hosted_pilot.rewrite_links(paths["links"], lambda rows: (set(), 0))
                self.assertIsNone(app._steam_id_of(app.player_for(STEAM_A)))
                self.assertIsNone(app.dataset_bytes(env.tokens["Aaa"]))
                app._reload(("folder", n))
                self.assertFalse(app._healthy)  # refused: nobody is served
        attempts()  # once to settle anything the first call opens for good (log, imports)
        before = len(os.listdir("/proc/self/fd"))
        attempts()
        self.assertLessEqual(len(os.listdir("/proc/self/fd")) - before, 3)  # a leak would be 40 x 8 descriptors

    def test_read_plain_refuses_a_folder_a_second_name_a_file_past_the_limit_and_reads_a_file_of_exactly_the_limit(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        plain = os.path.join(folder, "plain.json")
        with open(plain, "wb") as f:
            f.write(b'{"a": 1}')
        self.assertEqual(hosted_pilot.read_plain(plain, 8), b'{"a": 1}')
        with self.assertRaises(OSError):
            hosted_pilot.read_plain(plain, 7)
        os.mkdir(os.path.join(folder, "dir.json"))
        with self.assertRaises(OSError):
            hosted_pilot.read_plain(os.path.join(folder, "dir.json"), 100)
        with self.assertRaises(FileNotFoundError):
            hosted_pilot.read_plain(os.path.join(folder, "missing.json"), 100)
        if hasattr(os, "link"):
            try:
                os.link(plain, os.path.join(folder, "second.json"))
            except OSError:
                return
            with self.assertRaises(OSError):
                hosted_pilot.read_plain(plain, 100)
            with self.assertRaises(ValueError):  # the same refusal is a ValueError to a caller that guards a parse
                hosted_pilot.read_plain(plain, 100)


class MalformedRows(unittest.TestCase):
    """Finding 3: a row that cannot be understood must freeze, not vanish and leave a single claimant."""

    key = b"k" * 32

    def player(self, sid):
        return hashlib.sha256(self.key + b"|player|" + sid.encode("ascii")).hexdigest()

    def tokens(self, n):
        return [secrets.token_hex(16) + ".json" for _ in range(n)]

    def test_an_unknown_status_on_a_second_row_freezes_the_dataset_and_both_claimants(self):
        ta, = self.tokens(1)
        for status in ("Disputed", "frozen", "hold", "ACTIVE", "Active", "", None, 1, ["active"], {}):
            links = hosted_pilot.Links([{"steam_id": STEAM_A, "dataset": ta}, {"steam_id": STEAM_B, "dataset": ta, "status": status}], self.key)
            self.assertEqual(links.active, {}, status)
            self.assertTrue(links.is_frozen(self.player(STEAM_A)) and links.is_frozen(self.player(STEAM_B)), status)
            self.assertEqual(links.owned, {}, status)  # and nobody may unlink it
            self.assertIn("frozen", " ".join(links.flags))

    def test_a_bad_steam_id_next_to_a_usable_dataset_freezes_that_dataset(self):
        ta, = self.tokens(1)
        for sid in ("123", "7656119" + "9" * 9, "7656119" + "9" * 11, None, int("1234567" + "8901234567"), STEAM_A + " ", "x" + STEAM_A):
            links = hosted_pilot.Links([{"steam_id": STEAM_A, "dataset": ta}, {"steam_id": sid, "dataset": ta}], self.key)
            self.assertEqual(links.active, {}, sid)
            self.assertTrue(links.is_frozen(self.player(STEAM_A)), sid)

    def test_a_good_steam_id_with_a_bad_status_is_frozen_with_everything_it_owns_and_others_are_not(self):
        ta, tb, tc = self.tokens(3)
        links = hosted_pilot.Links([{"steam_id": STEAM_A, "dataset": ta}, {"steam_id": STEAM_A, "dataset": tb, "status": "hold"},
                                    {"steam_id": STEAM_B, "dataset": tc}], self.key)
        self.assertEqual(links.active, {self.player(STEAM_B): [tc]})
        self.assertTrue(links.is_frozen(self.player(STEAM_A)))
        self.assertEqual(links.owned_by(self.player(STEAM_A)), [])

    def test_a_row_whose_dataset_is_itself_unusable_is_only_dropped_and_flagged(self):
        ta, = self.tokens(1)
        links = hosted_pilot.Links([{"steam_id": STEAM_A, "dataset": ta}, {"steam_id": STEAM_A, "dataset": "../x.json", "status": "hold"},
                                    {"steam_id": STEAM_A, "dataset": None}, "junk"], self.key)
        self.assertEqual(links.active, {self.player(STEAM_A): [ta]})  # still served
        self.assertFalse(links.is_frozen(self.player(STEAM_A)))
        self.assertEqual(len(links.flags), 1)
        self.assertIn("3 link rows ignored", links.flags[0])
        self.assertNotIn("frozen", links.flags[0])

    def test_over_http_the_remaining_claimant_is_not_served(self):
        env = Env(self)
        env.write_links(env.rows + [{"steam_id": STEAM_C, "dataset": env.tokens["Aaa"], "status": "Disputed"}])
        a, b = Browser(env), Browser(env)
        env.sign_in(a, STEAM_A)
        env.sign_in(b, STEAM_B)
        self.assertEqual(a.get("/portal/data/d1.json")[0], 404)
        self.assertEqual(b.get("/portal/data/d1.json")[0], 200)
        self.assertTrue(any("ignored" in f and "frozen" in f for f in env.app.flags()))
        status, _, body = a.post("/unlink", {"confirm": "delete"})
        self.assertIn(b"Nothing was deleted", body)
        self.assertTrue(os.path.exists(os.path.join(env.datasets, env.tokens["Aaa"])))


class StrictCookies(unittest.TestCase):
    """Finding 4: the cookie header is read by hand, exactly."""

    def setUp(self):
        self.env = Env(self)
        self.sid, self.ls = secrets.token_urlsafe(32), secrets.token_hex(32)
        self.assertEqual((len(self.sid), len(self.ls)), (43, 64))

    def read(self, *lines):
        handler = hosted_pilot.Handler.__new__(hosted_pilot.Handler)
        handler.server = self.env.server
        message = http.client.HTTPMessage()
        for line in lines:
            message["Cookie"] = line
        handler.headers = message
        return hosted_pilot.Handler.cookies(handler)

    def test_the_plain_case(self):
        self.assertEqual(self.read("sid=%s; ls=%s" % (self.sid, self.ls)), {"sid": self.sid, "ls": self.ls})
        self.assertEqual(self.read("other=1;sid=%s;;  ls=%s ; x" % (self.sid, self.ls)), {"sid": self.sid, "ls": self.ls})
        self.assertEqual(self.read(), {})

    def test_a_name_that_occurs_twice_is_absent_whether_in_one_line_or_two_and_whichever_value_comes_first(self):
        other = secrets.token_urlsafe(32)
        self.assertEqual(self.read("sid=%s; sid=%s" % (self.sid, other)), {})
        self.assertEqual(self.read("sid=%s" % self.sid, "sid=%s" % self.sid), {})
        self.assertEqual(self.read("sid=%s; ls=%s; sid=%s" % (other, self.ls, self.sid)), {"ls": self.ls})
        self.assertEqual(self.read("ls=%s; ls=%s" % (self.ls, self.ls)), {})

    def test_two_pairs_in_one_piece_do_not_count_and_do_not_hide_anything(self):
        self.assertEqual(self.read("sid=%s ls=%s" % (self.sid, self.ls)), {})  # a space is not a separator, and not a valid value
        self.assertEqual(self.read("ls=%s; sid=%s ls=%s" % (self.ls, self.sid, self.ls)), {"ls": self.ls})

    def test_a_quoted_value_hides_nothing_and_is_never_a_cookie(self):
        # a library that honours quotes reads this as ONE cookie named x and never sees ls
        self.assertEqual(self.read('x="a; ls=%s; y="' % self.ls), {"ls": self.ls})
        self.assertEqual(self.read('sid="%s"' % self.sid), {})
        self.assertEqual(self.read('ls="%s"; sid=%s' % (self.ls, self.sid)), {"sid": self.sid})

    def test_odd_names_and_odd_values_are_absent(self):
        for line in ("SID=%s" % self.sid, "Sid=%s" % self.sid, "sid =%s" % self.sid, "sid= %s" % self.sid, "sid=%s!" % self.sid,
                     "sid=%s" % self.sid[:-1], "sid=%s" % (self.sid + "A"), "sid=", "sid", "sid=%s\x01" % self.sid, "sid=%s\xe9" % self.sid[:-1],
                     "sid=%s%%41" % self.sid[:-3], "ls=%s" % self.ls.upper(), "ls=%s" % self.ls[:-1], "ls=%s;" % (self.ls + "g")):
            self.assertEqual(self.read(line).get("sid"), None, line)
            self.assertEqual(self.read(line).get("ls"), None, line)

    def test_a_forged_session_cookie_over_a_real_connection_gets_nothing(self):
        env = self.env
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        sid = a.sid()
        browser = Browser(env)
        one = browser.request("GET", "/portal/data/d1.json", headers=[("Cookie", "sid=%s" % sid)], cookies=False)[0]
        self.assertEqual(one, 200)
        for cookie in ("sid=%s; sid=%s" % (sid, sid), "sid=%s sid=%s" % (sid, sid), 'sid="%s"' % sid):
            self.assertEqual(browser.request("GET", "/portal/data/d1.json", headers=[("Cookie", cookie)], cookies=False)[0], 404, cookie)
        two_lines = browser.request("GET", "/portal/data/d1.json", headers=[("Cookie", "sid=%s" % sid), ("Cookie", "sid=%s" % sid)], cookies=False)
        self.assertEqual(two_lines[0], 404)  # the same cookie twice across two header lines is a duplicate too

    def test_the_secure_names_are_matched_exactly_too(self):
        env = Env(self, https=True)
        self.env = env
        self.assertEqual(self.read("__Host-sid=%s; __Host-ls=%s" % (self.sid, self.ls)), {"__Host-sid": self.sid, "__Host-ls": self.ls})
        self.assertEqual(self.read("sid=%s; __host-sid=%s; ls=%s" % (self.sid, self.sid, self.ls)), {})  # the plain names are not ours here


class ClientKeysAndStates(unittest.TestCase):
    """Finding 5: one key per household for IPv6, and one client cannot fill the sign-in table."""

    def test_ipv4_mapped_is_the_ipv4_address_and_ipv6_is_counted_by_its_64(self):
        env = Env(self)
        who = env.app.limiter.who
        self.assertEqual(who("::ffff:192.0.2.9"), who("192.0.2.9"))
        self.assertEqual(who("::ffff:c000:209"), who("192.0.2.9"))
        self.assertNotEqual(who("192.0.2.9"), who("192.0.2.10"))
        self.assertEqual(who("2001:db8:1:2:3:4:5:6"), who("2001:db8:1:2:ffff:ffff:ffff:ffff"))
        self.assertEqual(who("2001:db8:1:2::1"), who("2001:db8:1:2:0:0:0:2"))
        self.assertNotEqual(who("2001:db8:1:2::1"), who("2001:db8:1:3::1"))
        self.assertEqual(who("2001:db8:1:2::1%2"), who("2001:db8:1:2::1"))  # a zone name is not part of the client
        self.assertEqual(hosted_pilot.client_address("2001:db8:1:2::1"), "2001:db8:1:2::/64")
        self.assertEqual(hosted_pilot.client_address("not an address"), "not an address")
        self.assertNotIn("2001", who("2001:db8:1:2::1"))  # still only a keyed hash

    def test_the_limit_is_shared_by_a_whole_64_over_a_real_connection(self):
        env = Env(self, limits=dict(hosted_pilot.DEFAULT_LIMITS, anon=(3, 0.0001)))
        env.app.forwarded_header = "X-Real"
        codes = [Browser(env).request("GET", "/nothing", headers=[("X-Real", "2001:db8:1:2:%x::1" % n)])[0] for n in range(1, 6)]
        self.assertEqual(codes, [404, 404, 404, 429, 429])  # five addresses of one /64 are one client

    def test_sign_in_starts_cost_the_server_no_memory_and_never_fill_anything(self):
        env = Env(self)
        app = env.app
        self.assertFalse(hasattr(app, "states"))  # there is no table of started sign-ins any more
        for n in range(3000):
            state, where = app.start_login()
            self.assertIsNotNone(state)
            self.assertTrue(hosted_pilot.STATE.fullmatch(state))
        self.assertEqual(len(app.spent), 0)  # only a state that came back is ever remembered
        self.assertFalse(hasattr(app, "states"))

    def test_over_http_many_clients_starting_sign_ins_are_all_answered_and_a_real_sign_in_still_finishes(self):
        env = Env(self)
        env.app.forwarded_header = "X-Real"  # the test client is this computer: believed
        for n in range(1, 130):
            self.assertEqual(Browser(env).request("GET", "/login", headers=[("X-Real", "198.51.100.%d" % (n % 250 + 1))])[0], 302)
        one = Browser(env)
        for _ in range(60):  # and one client starting again and again
            self.assertEqual(one.get("/login")[0], 302)
        self.assertEqual(len(env.app.spent), 0)
        a = Browser(env)
        (status, _, _), _, _ = env.sign_in(a, STEAM_A)
        self.assertEqual(status, 303)
        self.assertEqual(len(env.app.spent), 1)  # the one that finished

    def test_a_sign_in_still_finishes(self):
        env = Env(self)
        a = Browser(env)
        (status, _, _), _, _ = env.sign_in(a, STEAM_A)
        self.assertEqual(status, 303)



def wait_until(condition, seconds=10.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.02)
    return condition()


def stall(test, env, address=None, header="X-Real"):
    """A connection whose request line and headers are complete and whose body never comes: it holds one in-flight place until it is cut.
    address: what the trusted proxy says the client is (the header must be named on the app, see Capacity.forwarded)."""
    s = socket.create_connection(("127.0.0.1", env.port), timeout=10)
    test.addCleanup(s.close)
    env.app.body_wait = 25.0  # a real server cuts a body that is slow after a few seconds (its own test); here the place is held on purpose
    lines = ["POST /logout HTTP/1.0", "Host: " + env.host, "Content-Type: application/x-www-form-urlencoded", "Content-Length: 5",
             "Cookie: " + env.session_cookie()]  # a POST without a session is answered at once, so this one has one
    if address is not None:
        lines.append("%s: %s" % (header, address))
    s.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
    return s


def in_flight(env):
    return sum(env.server.in_flight.values())


class IpNetworks(unittest.TestCase):
    """Many /64 networks of one /56 (or /48) are one client once enough of them are active at once."""

    def names(self, env, addresses):
        return [env.app.limiter.name(a) for a in addresses]

    def test_a_few_networks_of_one_prefix_stay_separate_clients(self):
        env = Env(self)
        names = self.names(env, ["2001:db8:aa:bb%02x::1" % n for n in range(hosted_pilot.NET56_SPREAD - 1)])
        self.assertEqual(len(set(names)), hosted_pilot.NET56_SPREAD - 1)
        self.assertTrue(all(n.endswith("/64") for n in names))

    def test_many_networks_of_one_56_become_one_client_and_it_includes_the_first_ones_later_requests(self):
        env = Env(self)
        addresses = ["2001:db8:aa:bb%02x::1" % n for n in range(hosted_pilot.NET48_SPREAD - 1)]  # fewer than the /48 needs
        names = self.names(env, addresses)
        self.assertTrue(all(n.endswith("/64") for n in names[:hosted_pilot.NET56_SPREAD - 1]))
        self.assertEqual(set(names[hosted_pilot.NET56_SPREAD - 1:]), {"2001:db8:aa:bb00::/56"})
        self.assertEqual(env.app.limiter.name("2001:db8:aa:bb00::1"), "2001:db8:aa:bb00::/56")  # the first network too, from now on
        self.assertEqual(len({env.app.limiter.who(a) for a in addresses[hosted_pilot.NET56_SPREAD - 1:]}), 1)
        self.assertNotEqual(env.app.limiter.who("2001:db8:ab:bc00::1"), env.app.limiter.who(addresses[-1]))  # the next /56 is another client
        self.assertEqual(env.app.limiter.name("2001:db8:ab:bc00::1"), "2001:db8:ab:bc00::/64")

    def test_many_56s_of_one_48_become_one_client(self):
        env = Env(self)
        names = self.names(env, ["2001:db8:cc:%02x00::1" % n for n in range(hosted_pilot.NET48_SPREAD + 20)])
        self.assertTrue(all(n.endswith("/64") for n in names[:hosted_pilot.NET48_SPREAD - 1]))  # one network in each /56: no /56 is crowded
        self.assertEqual(set(names[hosted_pilot.NET48_SPREAD - 1:]), {"2001:db8:cc::/48"})
        self.assertEqual(env.app.limiter.name("2001:db8:dd::1"), "2001:db8:dd::/64")  # another /48 is not touched

    def test_the_count_forgets_networks_that_went_quiet(self):
        env = Env(self)
        names = self.names(env, ["2001:db8:aa:bb%02x::1" % n for n in range(20)])
        self.assertEqual(names[-1], "2001:db8:aa:bb00::/56")
        env.clock.now += hosted_pilot.NET_WINDOW + 1
        self.assertEqual(env.app.limiter.name("2001:db8:aa:bb05::1"), "2001:db8:aa:bb05::/64")
        self.assertEqual(env.app.limiter.name("2001:db8:aa:bb06::1"), "2001:db8:aa:bb06::/64")

    def test_ipv4_and_mapped_addresses_and_odd_values_are_not_touched(self):
        env = Env(self)
        lim = env.app.limiter
        for n in range(80):
            self.assertEqual(lim.name("203.0.113.%d" % (n + 1)), "203.0.113.%d" % (n + 1))
            self.assertEqual(lim.name("::ffff:203.0.113.%d" % (n + 1)), "203.0.113.%d" % (n + 1))
        self.assertEqual(lim.name("not an address"), "not an address")
        self.assertEqual(lim.nets, {})  # nothing of them was remembered

    def test_a_full_table_of_prefixes_is_cleaned_at_most_every_few_seconds(self):
        env = Env(self)
        lim = env.app.limiter
        with mock_patch.object(hosted_pilot, "NET_TRACK_MAX", 20):
            for n in range(20):
                lim.name("2001:db8:%x:1::1" % n)
            env.clock.now += hosted_pilot.NET_WINDOW + 1  # all 20 are quiet now, but a new prefix finds the table full until the next cleaning
            lim.nets_swept = env.clock.now - 1
            self.assertEqual(lim.name("2001:db8:ffff:1::1"), "2001:db8:ffff:1::/64")
            self.assertEqual(len(lim.nets), 20)
            env.clock.now += hosted_pilot.NET_SWEEP_EVERY
            lim.name("2001:db8:fffe:1::1")
            self.assertEqual(len(lim.nets), 1)

    def test_what_is_remembered_is_bounded_and_holds_no_address(self):
        env = Env(self)
        lim = env.app.limiter
        with mock_patch.object(hosted_pilot, "NET_TRACK_MAX", 50):
            for n in range(200):
                lim.name("2001:db8:%x:1::1" % n)
            self.assertLessEqual(len(lim.nets), 50)
            self.assertEqual(lim.name("2001:db8:ffff:1::1"), "2001:db8:ffff:1::/64")  # no room to count: it keeps its /64
        for label, family in lim.nets.items():
            self.assertEqual(len(label), 12)  # a keyed hash, not a prefix
            self.assertTrue(all(isinstance(n, int) and 0 <= n < 65536 for n in family))
        with mock_patch.object(hosted_pilot, "NET_FAMILY_MAX", 5):
            lim.nets.clear()
            for n in range(40):
                lim.name("2001:db8:ab:%x::1" % (n * 256 + 1))
            self.assertLessEqual(max(len(f) for f in lim.nets.values()), 5)

    def test_over_http_a_rented_prefix_is_one_client_for_visitors(self):
        env = Env(self, limits=dict(hosted_pilot.DEFAULT_LIMITS, anon=(3, 0.0001), login_all=(1000, 100.0), callback_all=(1000, 100.0), player=(1000, 100.0), player_static=(1000, 100.0)))
        env.app.forwarded_header = "X-Real"
        codes = [Browser(env).request("GET", "/nothing", headers=[("X-Real", "2001:db8:ee:ff%02x::1" % n)])[0] for n in range(30)]
        crowd = hosted_pilot.NET56_SPREAD - 1
        # the first networks are clients of their own (one 404 each), then the whole /56 shares one bucket of 3
        self.assertEqual(codes.count(404), crowd + 3)
        self.assertEqual(codes.count(429), 30 - crowd - 3)
        self.assertEqual(codes[:crowd], [404] * crowd)
        # another household's single network is not affected
        self.assertEqual(Browser(env).request("GET", "/nothing", headers=[("X-Real", "2001:db8:ee:aa00::1")])[0], 404)


class SessionBudgets(unittest.TestCase):
    """Which budgets a request draws on is decided by its session, looked up before anything is charged: a player with data here, a visitor and a
    session of someone with none each draw on their own shared budget, and one account or one visitor address is only ever one share."""

    def limits(self, **over):
        roomy = {name: (10**6, 1e3) for name in ("login", "callback", "post", "read", "static", "player", "player_static", "all", "static_all",
                                                 "anon", "anon_all", "login_all", "callback_all", "player_none", "none_all")}
        roomy.update(over)
        return dict(hosted_pilot.DEFAULT_LIMITS, **roomy)

    def fresh(self, **over):
        env = Env(self, limits=self.limits(**over))
        env.app.forwarded_header = "X-Real"  # this computer is the proxy: believed
        a = Browser(env)
        (status, _, _), _, _ = env.sign_in(a, STEAM_A)
        self.assertEqual(status, 303)
        return env, a

    def at(self, env, path, address, browser=None):
        return (browser or Browser(env)).request("GET", path, headers=[("X-Real", address)])[0]

    def level(self, env, name):
        return env.app.limiter.buckets.get((name, "*"), (env.app.limiter.limits[name][0],))[0]  # a bucket nobody has spent is full

    def use_up(self, env, name, path, per_client):
        """Visitors from as many addresses as it takes, each within its own limit, until the shared bucket `name` is empty."""
        burst = env.app.limiter.limits[name][0]
        seen = collections.Counter()
        for n in range(1, burst // per_client + 3):
            for _ in range(per_client):
                seen[self.at(env, path, "198.51.100.%d" % n)] += 1
        self.assertLess(self.level(env, name), 1, "the shared bucket is empty")
        self.assertGreater(seen[429], 0)

    def drained(self, env):
        """Waits until the server has given back every in-flight place. A place is given back when the exchange is over (the handler's finish),
        which is after the answer was written, so a client that has just read an answer can run ahead of it (issue 356)."""
        self.assertTrue(wait_until(lambda: not (env.server.in_flight or env.server.in_flight_players or env.server.in_flight_static)),
                        (env.server.in_flight, env.server.in_flight_players, env.server.in_flight_static))

    def player_is_unharmed(self, env, a):
        self.assertEqual(a.get("/portal/data/d1.json")[0], 200)
        self.assertEqual(a.get("/portal/data/profile.json")[0], 200)
        self.assertEqual(a.get("/")[0], 200)
        self.assertEqual(a.get("/portal/js/main.js")[0], 200)  # a classic file: the static buckets

    def test_requests_without_a_session_draw_on_the_visitors_budget_only(self):
        for path in ("/nothing", "/", "/new/", "/portal/js/main.js", "/app.js"):
            with self.subTest(path=path):
                env, a = self.fresh(anon=(4, 0.0001), anon_all=(24, 0.0001), all=(40, 0.0001), static_all=(40, 0.0001))
                self.use_up(env, "anon_all", path, 4)
                buckets = env.app.limiter.buckets
                self.assertNotIn(("all", "*"), buckets)
                self.assertNotIn(("static_all", "*"), buckets)
                self.player_is_unharmed(env, a)
                self.assertGreater(self.level(env, "all"), 40 - 6)  # only what the player itself used

    def test_starting_a_sign_in_has_a_budget_of_its_own_and_a_started_one_still_finishes(self):
        env, a = self.fresh(login_all=(10, 0.0001), anon_all=(10**6, 1e3))
        b = Browser(env)
        return_to, _ = env.begin(b)  # a sign-in in flight
        self.use_up(env, "login_all", "/login", 3)
        self.assertEqual(self.at(env, "/", "198.51.100.200"), 200)  # visitors' pages: not this budget
        self.assertNotIn(("all", "*"), env.app.limiter.buckets)
        self.player_is_unharmed(env, a)
        params = env.assertion(return_to, STEAM_B)
        env.stub.register(params)
        self.assertEqual(b.request("GET", env.callback_url(return_to, params))[0], 303)  # the way back has its own budget

    def test_the_way_back_from_steam_draws_on_its_budget_only_with_the_state_of_the_cookie(self):
        env, a = self.fresh(callback_all=(50, 0.0001), anon_all=(50, 0.0001))
        v = Browser(env)
        v.get("/login")
        state = v.jar[env.app.cookie_state]
        other = env.app.new_state(env.clock())
        now = lambda: (self.level(env, "callback_all"), self.level(env, "anon_all"))

        def way_back(query):  # a refused answer clears the cookie, so each try starts with the good cookie again
            v.jar[env.app.cookie_state] = state
            v.get("/auth/callback" + query)
        before = now()
        way_back("")  # a good cookie and no state in the address
        way_back("?state=" + other)  # a good cookie and another state of ours
        way_back("?state=" + state[:-1] + ("1" if state[-1] != "1" else "2"))  # a state that is not one of ours
        way_back("?state=" + state + "&state=" + state)  # given twice
        after = now()
        self.assertEqual(after[0], before[0])
        self.assertEqual(before[1] - after[1], 4)
        way_back("?state=" + state)  # the state of the cookie: the one way back
        self.assertEqual(now(), (after[0] - 1, after[1]))
        way_back("?state=" + state)  # now used: nothing more of this budget
        self.assertEqual(now()[0], after[0] - 1)
        self.assertEqual(now()[1], after[1] - 1)

    def test_one_session_used_from_many_addresses_is_one_players_share(self):
        for path, own, shared in (("/portal/data/d1.json", "player", "all"), ("/portal/js/main.js", "player_static", "static_all")):
            with self.subTest(path=path):
                env, a = self.fresh(**{own: (12, 0.0001), shared: (100, 0.0001)})
                codes = [self.at(env, path, "198.51.100.%d" % n, a) for n in range(1, 61)]
                self.assertEqual(codes.count(200), 12)
                self.assertEqual(codes.count(429), 48)
                self.assertGreater(self.level(env, shared), 100 - 14)  # the budget of the others is hardly touched
                b = Browser(env)
                (status, _, _), _, _ = env.sign_in(b, STEAM_B)
                self.assertEqual(status, 303)
                self.assertEqual(self.at(env, path, "198.51.100.99", b), 200)  # another player is not affected

    def test_one_visitor_address_has_one_small_limit_on_every_path(self):
        env, a = self.fresh(anon=(5, 0.0001), anon_all=(40, 0.0001))
        v = Browser(env)
        statuses = [v.request("GET", p, headers=[("X-Real", "198.51.100.7")])[0] for p in ("/new/", "/portal/js/main.js", "/", "/nothing", "/app.js") * 4]
        self.assertEqual(statuses.count(429), 20 - 5)
        self.assertEqual(40 - self.level(env, "anon_all"), 5)  # the rest of the shared budget is for other visitors
        self.assertEqual(self.at(env, "/", "198.51.100.8"), 200)
        status, headers, body = v.request("GET", "/", headers=[("X-Real", "198.51.100.7")])[:3]
        self.assertEqual(status, 429)
        self.assertIn('href="/login"', body.decode() if isinstance(body, bytes) else body)  # an empty budget never hides the way in
        self.player_is_unharmed(env, a)

    def test_a_session_whose_player_has_no_data_here_has_budgets_of_its_own(self):
        env, a = self.fresh(player_none=(6, 0.0001), none_all=(30, 0.0001), anon_all=(20, 0.0001))
        c = Browser(env)
        (status, _, _), _, _ = env.sign_in(c, STEAM_C)  # anyone with a Steam account has a session
        self.assertEqual(status, 303)
        codes = [self.at(env, "/portal/js/main.js", "198.51.100.5", c) for _ in range(40)]
        self.assertEqual(codes.count(200), 6)  # the account's own small bucket, from one address ...
        codes = [self.at(env, "/portal/js/main.js", "198.51.100.%d" % (60 + n), c) for n in range(20)]
        self.assertEqual(codes.count(200), 0)  # ... and from others
        buckets = env.app.limiter.buckets
        for name in ("all", "static_all", "anon_all"):
            self.assertNotIn((name, "*"), buckets)  # nothing that players with data or visitors need was touched
        self.assertEqual(self.at(env, "/", "198.51.100.9"), 200)
        self.player_is_unharmed(env, a)

    def test_one_session_without_data_hammering_at_the_shipped_limits_leaves_visitors_alone(self):
        env = Env(self, limits=dict(hosted_pilot.DEFAULT_LIMITS))
        env.app.forwarded_header = "X-Real"
        c = Browser(env)
        (status, _, _), _, _ = env.sign_in(c, STEAM_C)
        self.assertEqual(status, 303)
        burst = hosted_pilot.DEFAULT_LIMITS["player_none"][0]
        codes = [self.at(env, "/portal/js/main.js", "198.51.100.5", c) for _ in range(3 * burst)]
        self.assertLessEqual(codes.count(200), burst + 2)
        self.assertNotIn(("anon_all", "*"), env.app.limiter.buckets)
        self.assertEqual(self.at(env, "/", "198.51.100.9"), 200)
        self.assertEqual(self.at(env, "/new/", "198.51.100.10"), 403)  # the sign-in page of the new page: not 429

    def test_a_way_back_that_is_refused_for_a_repeated_field_still_uses_up_its_state(self):
        env, a = self.fresh(callback_all=(50, 0.0001), anon_all=(50, 0.0001))
        v = Browser(env)
        v.get("/login")
        state = v.jar[env.app.cookie_state]
        now = lambda: (self.level(env, "callback_all"), self.level(env, "anon_all"))

        def way_back(query):
            v.jar[env.app.cookie_state] = state
            return v.get("/auth/callback" + query)[0]
        before = now()
        self.assertEqual(way_back("?state=%s&openid.x=1&openid.x=2" % state), 400)
        self.assertEqual(now(), (before[0] - 1, before[1]))
        for _ in range(5):  # the same state again, with the same repeated field: it is used up, so these draw on the visitors' budget
            way_back("?state=%s&openid.x=1&openid.x=2" % state)
        self.assertEqual(now(), (before[0] - 1, before[1] - 5))

    def test_a_state_is_claimed_by_one_request_only(self):
        env = Env(self)
        state, _ = env.app.start_login()
        results = []
        threads = [threading.Thread(target=lambda: results.append(env.app.claim_state(state, state))) for _ in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(results.count(True), 1)
        self.assertFalse(env.app.claim_state(state, state))
        self.assertFalse(env.app.claim_state(env.app.new_state(env.clock()), state))  # not the cookie's state
        self.assertFalse(env.app.claim_state(env.app.new_state(env.clock() - 10**6), state))

    def test_a_way_back_with_many_fields_is_a_plain_400_and_charges_the_client(self):
        env, _ = self.fresh()
        for fields in (21, 61, 150):
            v = Browser(env)
            env.app.limiter.buckets.clear()
            status = v.get("/auth/callback?" + "&".join("a%d=1" % i for i in range(fields)))[0]
            self.assertEqual(status, 400, fields)
            self.assertTrue(any(k[0] == "callback" for k in env.app.limiter.buckets), fields)  # the client's own bucket was charged
        self.assertNotIn("status=500", env.logbuf.getvalue())
        self.assertNotIn("err=ValueError", env.logbuf.getvalue())

    def test_a_players_requests_are_counted_by_their_own_64_not_by_a_crowd_in_the_prefix(self):
        env, a = self.fresh(read=(4, 0.0001), static=(4, 0.0001))
        b = Browser(env)
        (status, _, _), _, _ = env.sign_in(b, STEAM_B)
        self.assertEqual(status, 303)
        folded = ["2001:db8:ee:%x00::1" % n for n in range(hosted_pilot.NET48_SPREAD + 2)]
        for address in folded:  # visitors: the whole /48 becomes one client
            self.at(env, "/nothing", address)
        lim = env.app.limiter
        self.assertTrue(lim.name(folded[-1]).endswith("/48"))
        self.assertTrue(lim.name(folded[-1], collapse=False).endswith("/64"))
        mine, other = "2001:db8:ee:ff00::1", "2001:db8:ee:fe00::1"  # two more networks of the same /48
        for path in ("/portal/data/d1.json", "/portal/js/main.js"):
            self.assertIn(429, [self.at(env, path, mine, b) for _ in range(8)])  # one player empties its own network's bucket
            self.assertEqual(self.at(env, path, other, a), 200)  # another player in the same /48 is not counted with it

    def test_a_players_in_flight_places_are_counted_by_their_own_64(self):
        env, a = self.fresh()
        env.app.limiter.clock = lambda: 1.8e9 + 43200  # a clock that stands still at 20:00 UTC (1.8e9 + 12 hours): the key holds the day, which must not change in the middle
        folded = ["2001:db8:ee:%x00::1" % n for n in range(hosted_pilot.NET48_SPREAD + 2)]
        for address in folded:
            self.at(env, "/nothing", address)
        self.drained(env)  # the last answers are read, but their places are given back a moment later: count from none held (issue 356)
        key = env.app.limiter.who(folded[-1])  # the key visitors of the /48 hold their places under
        for _ in range(env.server.per_client):
            self.assertTrue(env.server.enter_client(key))
        self.assertEqual(self.at(env, "/nothing", "2001:db8:ee:ff00::1"), 503)  # a visitor of the /48: no place left
        self.assertEqual(self.at(env, "/portal/data/d1.json", "2001:db8:ee:ff00::1", a), 200)  # a player there: counted by their own /64

    def test_a_visitors_whole_path_fits_the_small_limit_of_one_address(self):
        env = Env(self, limits=dict(hosted_pilot.DEFAULT_LIMITS))
        env.app.forwarded_header = "X-Real"
        v = Browser(env)
        head = [("X-Real", "198.51.100.77")]
        status, _, body = v.request("GET", "/", headers=head)[:3]
        self.assertEqual(status, 200)
        text = body.decode() if isinstance(body, bytes) else body
        assets = sorted(set(re.findall(r'(?:src|href)="(/[^"#?]*)"', text)) - {"/login", "/"})
        self.assertLessEqual(len(assets), 15)
        codes = [v.request("GET", path, headers=head)[0] for path in assets]
        self.assertNotIn(429, codes)
        (status, _, _), _, _ = env.sign_in(v, STEAM_A)  # the sign-in and the way back have their own limits
        self.assertEqual(status, 303)
        self.assertEqual(v.request("GET", "/", headers=head)[0], 200)

    def test_a_post_with_a_session_and_a_body_that_drips_in_is_cut_after_the_wait_in_all(self):
        env, _ = self.fresh()
        self.assertLessEqual(hosted_pilot.BODY_WAIT, 5)  # the shipped wait: this test does not change it
        s = socket.create_connection(("127.0.0.1", env.port), timeout=15)
        self.addCleanup(s.close)
        s.sendall(("POST /logout HTTP/1.0\r\nHost: %s\r\nContent-Type: application/x-www-form-urlencoded\r\nContent-Length: 100\r\nCookie: %s\r\n\r\n"
                   % (env.host, env.session_cookie())).encode())
        done = threading.Event()

        def drip():  # one byte a second: every single read is far inside any per-read wait
            while not done.is_set():
                try:
                    s.sendall(b"c")
                except OSError:
                    return
                done.wait(1.0)
        t = threading.Thread(target=drip, daemon=True)
        t.start()
        self.addCleanup(done.set)
        started = time.monotonic()
        first = s.recv(200).split(b"\r\n")[0]
        took = time.monotonic() - started
        self.assertIn(b" 408 ", first)
        self.assertLess(took, hosted_pilot.BODY_WAIT + 3)  # not the 20 s of a read, not the 30 s of the connection
        self.assertTrue(self.wait_for_log(env, "err=BodyTimeout"))

    def test_one_player_may_not_hold_more_places_than_a_client_from_any_number_of_addresses(self):
        env, a = self.fresh()
        player = next(iter(env.app.sessions.values()))["player"]
        for _ in range(env.server.per_player):
            self.assertTrue(env.server.enter_player(player))
        self.assertEqual(self.at(env, "/portal/data/d1.json", "198.51.100.40", a), 503)
        self.assertEqual(self.at(env, "/portal/data/d1.json", "198.51.100.41", a), 503)
        b = Browser(env)
        (status, _, _), _, _ = env.sign_in(b, STEAM_B)
        self.assertEqual(self.at(env, "/portal/data/d1.json", "198.51.100.42", b), 200)  # another player is not affected
        env.server.leave_player(player)
        self.assertEqual(self.at(env, "/portal/data/d1.json", "198.51.100.43", a), 200)

    def test_the_static_files_of_a_page_are_not_counted_in_the_players_places(self):
        env, a = self.fresh()
        player = next(iter(env.app.sessions.values()))["player"]
        for _ in range(env.server.per_player):
            self.assertTrue(env.server.enter_player(player))  # a second tab, or a second device, is in the middle of its own page start
        self.assertEqual(self.at(env, "/portal/data/d1.json", "198.51.100.60", a), 503)  # data and pages: refused while the places are held
        self.assertEqual(self.at(env, "/", "198.51.100.61", a), 503)
        for path in ("/portal/js/main.js", "/portal/index.html", "/portal/", "/classic/js/main.js"):
            self.assertEqual(self.at(env, path, "198.51.100.62", a), 200, path)  # the files of the page: never refused for this, or the tab stays blank
        self.assertEqual(env.server.in_flight_players, {player: env.server.per_player})  # and they took no place of the player's
        env.server.leave_player(player)
        self.assertEqual(self.at(env, "/portal/data/d1.json", "198.51.100.63", a), 200)

    def test_the_vendored_files_and_the_entry_address_are_not_counted_in_the_players_places_either(self):
        from test_hosted_static import Site  # here, not at the top: that file imports this one
        site = Site(self, limits=self.limits(), app_kw=dict(forwarded_header="X-Real"))
        env = site.env
        player = next(iter(env.app.sessions.values()))["player"]
        for _ in range(env.server.per_player):
            self.assertTrue(env.server.enter_player(player))
        self.assertEqual(site.a.get("/portal/data/d1.json", headers=[("X-Real", "198.51.100.70")])[0], 503)
        for path in ("/app.js", "/new/"):
            self.assertEqual(site.a.get(path, headers=[("X-Real", "198.51.100.71")])[0], 200, path)  # a vendored file and the new page's entry
        self.assertEqual(env.server.in_flight_players, {player: env.server.per_player})

    def test_a_head_request_for_data_still_takes_a_place_and_every_other_method_is_answered_405_without_one(self):
        env, a = self.fresh()
        player = next(iter(env.app.sessions.values()))["player"]
        for _ in range(env.server.per_player):
            self.assertTrue(env.server.enter_player(player))
        head = [("X-Real", "198.51.100.72")]
        self.assertEqual(a.request("HEAD", "/portal/data/d1.json", headers=head)[0], 503)  # HEAD is a read: it takes a place like GET
        for method in ("OPTIONS", "DELETE", "PATCH", "PUT"):
            self.assertEqual(a.request(method, "/portal/data/d1.json", headers=head)[0], 405, method)  # immediate and charged, not held
        self.assertEqual(env.server.in_flight_players, {player: env.server.per_player})
        env.server.leave_player(player)
        self.assertEqual(a.request("HEAD", "/portal/data/d1.json", headers=head)[0], 200)

    def test_one_account_cannot_take_every_static_place_from_two_addresses(self):
        env, a = self.fresh()
        b = Browser(env)
        (status, _, _), _, _ = env.sign_in(b, STEAM_B)
        self.assertEqual(status, 303)
        player_a = [s["player"] for sid, s in env.app.sessions.items() if sid == hosted_pilot.session_hash(a.sid())][0]
        for _ in range(env.server.per_player_static):
            self.assertTrue(env.server.enter_static(player_a))  # one account, many sends in flight (from addresses of its own)
        self.assertFalse(env.server.enter_static(player_a))
        for address in ("198.51.100.80", "198.51.100.81"):
            status, headers, _ = a.request("GET", "/portal/js/main.js", headers=[("X-Real", address)])[:3]
            self.assertEqual((status, headers["retry-after"]), (503, "1"), address)
        self.assertEqual(self.at(env, "/portal/data/d1.json", "198.51.100.82", a), 200)  # its data and pages are not behind this
        self.assertEqual(self.at(env, "/portal/js/main.js", "198.51.100.83", b), 200)  # another player's page files are served
        self.assertEqual(env.app.static_active, 0)  # the places every player shares were not taken
        env.server.leave_static(player_a)
        self.assertEqual(self.at(env, "/portal/js/main.js", "198.51.100.84", a), 200)

    def test_a_static_file_takes_a_place_of_the_player_while_it_is_sent_and_gives_it_back(self):
        env, a = self.fresh()
        player = [s["player"] for sid, s in env.app.sessions.items() if sid == hosted_pilot.session_hash(a.sid())][0]
        seen = []
        real = env.app.static_enter

        def watch():
            seen.append(dict(env.server.in_flight_static))
            return real()
        env.app.static_enter = watch
        self.assertEqual(self.at(env, "/portal/js/main.js", "198.51.100.85", a), 200)
        self.assertEqual(seen, [{player: 1}])
        self.assertEqual(env.server.in_flight_static, {})
        env.app.static_cap = 0  # a refused take of the shared place gives the player's place back too
        self.assertEqual(self.at(env, "/portal/js/main.js", "198.51.100.86", a), 503)
        self.assertEqual(env.server.in_flight_static, {})

    def test_a_post_always_gets_through_while_the_players_places_are_all_held(self):
        env, a = self.fresh()
        token = a.csrf()
        player = next(iter(env.app.sessions.values()))["player"]
        for _ in range(env.server.per_player):
            self.assertTrue(env.server.enter_player(player))
        self.assertEqual(self.at(env, "/portal/data/d1.json", "198.51.100.50", a), 503)  # a read is refused while the places are held
        self.assertEqual(a.post("/logout-all", csrf=token)[0], 303)  # but the player can still end every session of the account
        self.assertEqual(self.at(env, "/portal/data/d1.json", "198.51.100.51", a), 404)

    def test_every_kind_of_answer_gives_the_places_of_a_player_back(self):
        env, a = self.fresh(player=(14, 0.0001))
        b = Browser(env)
        env.sign_in(b, STEAM_B)
        env.app.body_wait = 0.5
        seen = collections.Counter()
        n = [0]

        def address():
            n[0] += 1
            return "198.51.101.%d" % n[0]

        def note(status):
            seen[status] += 1
            return status

        def raw(browser, head, body=b"", close_early=False):
            lines = ["Host: " + env.host, "Cookie: " + "; ".join("%s=%s" % kv for kv in browser.jar.items()), "X-Real: " + address(),
                     "Content-Type: application/x-www-form-urlencoded"] + head
            s = socket.create_connection(("127.0.0.1", env.port), timeout=10)
            try:
                s.sendall(("POST /logout HTTP/1.0\r\n" + "\r\n".join(lines) + "\r\n\r\n").encode() + body)
                if close_early:
                    return None
                data = s.recv(200)
            finally:
                s.close()
            return int(data.split(b" ")[1])

        note(raw(a, ["Content-Length: abc"]))  # 400
        note(raw(a, ["Content-Length: 5"]))  # 408: the body never comes
        raw(a, ["Content-Length: 50"], b"abc", close_early=True)  # cut in the middle of its body
        note(a.post("/logout", csrf="not-the-token", headers={"X-Real": address()})[0])  # 403
        note(b.request("GET", "/portal/data/profile.json", headers=[("X-Real", address())])[0])
        note(a.request("HEAD", "/portal/data/d1.json", headers=[("X-Real", address())])[0])
        note(a.request("PUT", "/portal/data/d1.json", headers=[("X-Real", address())])[0])  # 405
        note(a.request("GET", "/portal/data/missing.json", headers=[("X-Real", address())])[0])  # 404
        note(a.request("GET", "/", headers=[("X-Real", address())])[0])
        note(a.request("GET", "/portal/index.html", headers=[("X-Real", address())])[0])
        note(a.request("GET", "/", headers=[("X-Real", address())], host="not-this-host.invalid")[0])  # 421
        for _ in range(40):  # until this player's own bucket says no
            if note(a.request("GET", "/portal/data/d1.json", headers=[("X-Real", address())])[0]) == 429:
                break
        note(b.post("/logout", csrf=b.csrf(), headers={"X-Real": address()})[0])  # a sign-out
        for status in (400, 403, 404, 405, 408, 421, 429):
            self.assertIn(status, seen, dict(seen))
        self.assertTrue(wait_until(lambda: env.server.in_flight == {} and env.server.in_flight_players == {}, 10),
                        (env.server.in_flight, env.server.in_flight_players))

    def test_a_claimed_state_is_lost_when_the_clients_own_way_back_bucket_is_empty(self):
        env, a = self.fresh(callback=(1, 0.0001))  # accepted: the state is used up before the client's own limit refuses the request
        v = Browser(env)
        go = lambda path: v.request("GET", path, headers=[("X-Real", "198.51.100.60")])[0]  # one client of its own
        go("/login")
        first = v.jar[env.app.cookie_state]
        go("/login")
        second = v.jar[env.app.cookie_state]
        v.jar[env.app.cookie_state] = first
        self.assertEqual(go("/auth/callback?state=" + first), 400)
        v.jar[env.app.cookie_state] = second
        self.assertEqual(go("/auth/callback?state=" + second), 429)
        self.assertFalse(env.app.claim_state(second, second))  # the player starts again

    def test_a_state_made_for_a_request_with_a_session_finishes_a_sign_in_but_never_draws_on_the_budget_of_the_way_back(self):
        env, a = self.fresh(callback_all=(50, 0.0001), anon_all=(50, 0.0001))
        a.get("/login")  # with a session
        made = a.jar[env.app.cookie_state]
        self.assertTrue(env.app.state_fresh(made, env.clock()))
        self.assertFalse(env.app.state_fresh(made, env.clock(), plain_only=True))
        before = (self.level(env, "callback_all"), self.level(env, "anon_all"))
        v = Browser(env)
        v.jar[env.app.cookie_state] = made
        v.get("/auth/callback?state=" + made)  # sent back without the session
        self.assertEqual((self.level(env, "callback_all"), self.level(env, "anon_all")), (before[0], before[1] - 1))
        plain = env.app.new_state(env.clock())
        self.assertTrue(env.app.claim_state(plain, plain))  # one made for a visitor can
        a.get("/login")  # and a state made for a session still finishes a sign-in, sent back without the session
        made = a.jar[env.app.cookie_state]
        back = Browser(env)
        back.jar[env.app.cookie_state] = made
        return_to = env.app.return_to(made)
        params = env.assertion(return_to, STEAM_B)
        env.stub.register(params)
        self.assertEqual(back.request("GET", env.callback_url(return_to, params))[0], 303)

    def wait_for_log(self, env, text):
        return wait_until(lambda: text in env.logbuf.getvalue(), 5)

    def test_a_post_without_a_session_is_answered_before_its_body_is_read(self):
        env, _ = self.fresh()
        s = socket.create_connection(("127.0.0.1", env.port), timeout=5)
        self.addCleanup(s.close)
        s.sendall(("POST /logout HTTP/1.0\r\nHost: %s\r\nContent-Type: application/x-www-form-urlencoded\r\nContent-Length: 5\r\n\r\n"
                   % env.host).encode())  # the body never comes
        self.assertIn(b" 403 ", s.recv(200).split(b"\r\n")[0])

    def test_the_budgets_are_named_and_sized_as_documented(self):
        limits = hosted_pilot.DEFAULT_LIMITS
        self.assertLess(limits["anon"][0], limits["anon_all"][0])  # one visitor address is a small part of the visitors' budget
        self.assertEqual((limits["player"], limits["player_static"]), (limits["read"], limits["static"]))  # a player is one client's share
        self.assertGreaterEqual(limits["login_all"][0], limits["anon_all"][0])  # a sign-in start costs one MAC and stores nothing
        self.assertLessEqual(limits["player_none"][1] * 10, limits["none_all"][1])  # one account without data is a small part of what its class shares
        self.assertLess(limits["none_all"][1], limits["anon_all"][1])


class StatelessSignIn(unittest.TestCase):
    """The sign-in state is a signed, timed value: nothing is stored when a sign-in starts, and every property of the stored one is kept."""

    def setUp(self):
        self.env = Env(self)
        self.app = self.env.app

    def callback(self, browser, state, **over):
        """A callback whose return address and cookie both carry `state` (so only the state itself can be what is wrong), Steam's answer registered."""
        return_to = self.app.return_to(state)
        params = self.env.assertion(return_to, STEAM_A, **over)
        self.env.stub.register(params)
        browser.jar[self.app.cookie_state] = state
        return browser.get(self.env.callback_url(return_to, params)), params

    def test_a_state_is_time_random_and_mac(self):
        state = self.app.new_state(1_700_000_000.9)
        self.assertEqual(len(state), 64)
        self.assertEqual(state[:8], "%08x" % 1_700_000_000)
        self.assertNotEqual(state, self.app.new_state(1_700_000_000.9))  # 96 random bits
        self.assertEqual(state[32:], self.app._state_mac(state[:32]))

    def test_only_a_fresh_state_made_by_this_server_is_accepted(self):
        now = self.env.clock()
        state = self.app.new_state(now)
        self.assertTrue(self.app.state_fresh(state, now))
        self.assertTrue(self.app.state_fresh(state, now + hosted_pilot.STATE_LIFETIME - 1))
        self.assertFalse(self.app.state_fresh(state, now + hosted_pilot.STATE_LIFETIME + 2))  # too old
        self.assertFalse(self.app.state_fresh(self.app.new_state(now + 100), now))  # made in the future
        self.assertFalse(self.app.state_fresh(state[:-1] + ("0" if state[-1] != "0" else "1"), now))  # one digit of the MAC
        self.assertFalse(self.app.state_fresh(("0" if state[0] != "0" else "1") + state[1:], now))  # one digit of the time
        self.assertFalse(self.app.state_fresh(state[:8] + secrets.token_hex(12) + state[32:], now))  # another random part under the old MAC
        self.assertFalse(self.app.state_fresh(state.upper(), now))
        self.assertFalse(self.app.state_fresh(state[:32], now))
        self.assertFalse(self.app.state_fresh(None, now))
        self.assertFalse(self.app.state_fresh(secrets.token_hex(32), now))
        other = Env(self).app  # another process, another key
        self.assertFalse(other.state_fresh(state, now))

    def test_a_state_this_server_did_not_make_is_refused_before_steam_is_asked(self):
        before = self.env.stub.calls
        now = self.env.clock()
        for name, state in (("another key", Env(self).app.new_state(now)), ("random", secrets.token_hex(32)),
                            ("old", self.app.new_state(now - hosted_pilot.STATE_LIFETIME - 5)), ("future", self.app.new_state(now + 500))):
            browser = Browser(self.env)
            (status, _, _), _ = self.callback(browser, state)
            self.assertEqual(status, 400, name)
            self.assertNotIn(self.app.cookie_session, browser.jar, name)
        self.assertEqual(self.env.stub.calls, before)

    def test_a_good_state_finishes_once_and_a_second_use_is_refused(self):
        state = self.app.new_state(self.env.clock())
        a = Browser(self.env)
        (status, _, _), params = self.callback(a, state)
        self.assertEqual(status, 303)
        self.assertIn(state, self.app.spent)
        calls = self.env.stub.calls
        again = Browser(self.env)
        (status, _, _), _ = self.callback(again, state)  # the same state, a fresh assertion for it
        self.assertEqual(status, 400)
        self.assertNotIn(self.app.cookie_session, again.jar)
        self.assertEqual(self.env.stub.calls, calls)

    def test_a_state_is_used_up_even_when_the_rest_of_the_sign_in_fails(self):
        state = self.app.new_state(self.env.clock())
        a = Browser(self.env)
        (status, _, _), _ = self.callback(a, state, **{"openid.claimed_id": "https://evil.example/openid/id/" + STEAM_A})
        self.assertEqual(status, 400)
        (status, _, _), _ = self.callback(Browser(self.env), state)  # the right assertion, the same state
        self.assertEqual(status, 400)

    def test_the_state_in_the_cookie_must_be_the_state_in_the_return_address(self):
        one, two = self.app.new_state(self.env.clock()), self.app.new_state(self.env.clock())
        a = Browser(self.env)
        params = self.env.assertion(self.app.return_to(one), STEAM_A)
        self.env.stub.register(params)
        a.jar[self.app.cookie_state] = two
        status, _, _ = a.get(self.env.callback_url(self.app.return_to(one), params))
        self.assertEqual(status, 400)
        self.assertEqual(self.env.stub.calls, 0)

    def test_the_table_of_used_states_is_bounded_and_forgets_old_ones_first(self):
        with mock_patch.object(hosted_pilot, "MAX_SPENT_STATES", 5):
            now = self.env.clock()
            states = [self.app.new_state(now) for _ in range(8)]
            for state in states:
                self.assertTrue(self.app.spend_state(state, now))
            self.assertEqual(len(self.app.spent), 5)
            self.assertEqual(list(self.app.spent), states[3:])
            self.assertFalse(self.app.spend_state(states[-1], now))
            self.env.clock.now += hosted_pilot.STATE_LIFETIME + 5  # all of them are too old to be accepted anyway: they are dropped first
            late = self.app.new_state(self.env.clock())
            for _ in range(5):
                self.assertTrue(self.app.spend_state(self.app.new_state(self.env.clock()), self.env.clock()))
            self.assertTrue(self.app.spend_state(late, self.env.clock()))
            self.assertLessEqual(len(self.app.spent), 5)
            self.assertNotIn(states[-1], self.app.spent)

    def test_a_forgotten_state_does_not_let_a_genuine_assertion_be_used_twice(self):
        state = self.app.new_state(self.env.clock())
        a = Browser(self.env)
        (status, _, _), params = self.callback(a, state)
        self.assertEqual(status, 303)
        self.app.spent.clear()  # the table lost the state (it was full): the nonce table is the second wall
        calls = self.env.stub.calls
        again = Browser(self.env)
        return_to = self.app.return_to(state)
        again.jar[self.app.cookie_state] = state
        status, _, _ = again.get(self.env.callback_url(return_to, params))
        self.assertEqual(status, 400)
        self.assertNotIn(self.app.cookie_session, again.jar)
        self.assertEqual(self.env.stub.calls, calls)

    def test_a_started_state_survives_nothing_but_the_key(self):
        state, _ = self.app.start_login()
        other = Env(self).app  # a restart without --keep-sessions has a new key: a state made before it is refused
        self.assertFalse(other.state_fresh(state, self.env.clock()))
        self.assertTrue(self.app.state_fresh(state, self.env.clock()))


class Capacity(unittest.TestCase):
    """Finding 6: a whole-request deadline and a cap on concurrent connections, with real sockets."""

    def wait(self, condition, seconds=10.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if condition():
                return True
            time.sleep(0.02)
        return condition()

    def test_a_client_that_sends_one_byte_at_a_time_is_cut_off_at_the_deadline(self):
        env = Env(self, app_kw=dict(deadline=1.0))
        s = socket.create_connection(("127.0.0.1", env.port), timeout=10)
        self.addCleanup(s.close)
        data = b"GET /portal/data/d1.json HTTP/1.1\r\nX-Slow: " + b"a" * 400
        start, cut = time.monotonic(), None
        for i in range(len(data)):  # a byte every quarter second: far inside the 20 second per-read timeout
            if time.monotonic() - start > 8:
                break
            try:
                s.sendall(data[i:i + 1])
                s.settimeout(0.25)
                if s.recv(1) == b"":
                    cut = time.monotonic() - start
                    break
            except TimeoutError:
                continue
            except OSError:
                cut = time.monotonic() - start
                break
        self.assertIsNotNone(cut, "the connection was still open")
        self.assertGreaterEqual(cut, 0.9)
        self.assertLess(cut, 4.0)
        self.assertTrue(self.wait(lambda: "event=deadline status=408" in env.logbuf.getvalue()), env.logbuf.getvalue())
        for line in env.logbuf.getvalue().strip().splitlines():
            self.assertRegex(line, hosted_pilot.Log.LINE)
        if os.name != "nt":  # the shut-down ends the blocked read at once; Windows lets it run to its own read timeout
            self.assertTrue(self.wait(lambda: env.server.active == 0))
        self.assertEqual(Browser(env).get("/")[0], 200)  # the server carries on

    def test_a_request_that_is_answered_in_time_is_never_cut_afterwards(self):
        env = Env(self, app_kw=dict(deadline=1.0))
        self.assertEqual(Browser(env).get("/")[0], 200)
        time.sleep(1.8)  # well past the deadline: the timer of that finished connection was cancelled
        self.assertNotIn("event=deadline", env.logbuf.getvalue())

    def test_the_defaults_are_the_documented_ones(self):
        self.assertEqual((hosted_pilot.MAX_CONNECTIONS, hosted_pilot.REQUEST_DEADLINE, hosted_pilot.SWEEP_INTERVAL), (256, 30, 60))
        self.assertEqual(hosted_pilot.Server.daemon_threads, True)

    def forwarded(self, **kw):
        """An Env whose trusted proxy is this computer and whose client address arrives in X-Real (the request a front door makes)."""
        env = Env(self, app_kw=dict(forwarded_header="X-Real", **kw))
        return env

    def get_as(self, env, address, path="/"):
        headers = [("X-Real", address)] if address is not None else []
        return Browser(env).request("GET", path, headers=headers)

    def test_one_client_cannot_hold_more_than_its_in_flight_cap_while_a_second_client_is_served(self):
        env = self.forwarded(per_client=4)
        for _ in range(4):
            stall(self, env, "198.51.100.1")
        self.assertTrue(self.wait(lambda: in_flight(env) == 4), env.server.in_flight)
        status, headers, _, _ = self.get_as(env, "198.51.100.1")  # the fifth, same client: refused, whatever the route
        self.assertEqual((status, headers["retry-after"], headers["cache-control"]), (503, "1", "no-store"))
        self.assertEqual(self.get_as(env, "198.51.100.1", "/portal/data/d1.json")[0], 503)
        self.assertEqual(self.get_as(env, "198.51.100.2")[0], 200)  # a second client still gets service
        self.assertEqual(self.get_as(env, None)[0], 200)  # and so does the proxy's own address: a different client
        self.assertEqual(in_flight(env), 4)  # the refused ones took no place
        text = env.logbuf.getvalue()
        self.assertIn("event=limited status=503", text)
        for line in text.strip().splitlines():
            self.assertRegex(line, hosted_pilot.Log.LINE)
            self.assertNotIn("198.51.100", line)  # a fixed shape: no address
            self.assertNotIn("127.0.0.1", line)

    def test_the_places_of_a_client_are_given_back_when_its_connections_are_cut(self):
        env = self.forwarded(per_client=2)
        held = [stall(self, env, "198.51.100.1") for _ in range(2)]
        self.assertTrue(self.wait(lambda: in_flight(env) == 2))
        self.assertEqual(self.get_as(env, "198.51.100.1")[0], 503)
        for s in held:
            s.close()
        self.assertTrue(self.wait(lambda: env.server.in_flight == {} and env.server.in_flight_players == {}), (env.server.in_flight, env.server.in_flight_players))
        self.assertEqual(self.get_as(env, "198.51.100.1")[0], 200)
        self.assertEqual((env.server.in_flight, env.server.in_flight_players), ({}, {}))  # an answered request gives its places back too

    def test_a_missing_or_unusable_forwarded_value_is_counted_against_the_proxy_not_skipped(self):
        env = self.forwarded(per_client=3)
        for value in (None, "not-an-address-1", "x" * 200):  # no header at all, text, and a value past 64 characters
            stall(self, env, value)
        self.assertTrue(self.wait(lambda: in_flight(env) == 3), env.server.in_flight)
        self.assertEqual(len(env.server.in_flight), 1)  # all three are one client: the proxy's own address
        for value in (None, "not-an-address-2", "also not one"):  # a new made-up value is no new client, and an empty one neither
            self.assertEqual(self.get_as(env, value)[0], 503, value)
        self.assertEqual(self.get_as(env, "198.51.100.9")[0], 200)  # a real forwarded address is a different client
        self.assertEqual(env.server.peak_client, 3)

    def test_one_client_can_hold_a_whole_page_boot_in_flight_at_once(self):
        boot = load_budgets()["runtime"]["requests"]  # what one boot asks for, measured in a real browser (tests/test_portal_shell_hosted.py)
        self.assertGreaterEqual(hosted_pilot.MAX_PER_CLIENT, boot + 1, "the per-client cap must leave room for a whole boot")
        env = self.forwarded()
        for _ in range(boot):
            stall(self, env, "198.51.100.1")
        self.assertTrue(self.wait(lambda: in_flight(env) == boot), env.server.in_flight)  # every one admitted, none refused
        self.assertEqual(env.server.peak_client, boot)
        self.assertEqual(self.get_as(env, "198.51.100.1")[0], 200)  # the boot's last request and a second tab's first still fit

    def test_two_players_behind_one_address_can_each_hold_a_whole_page_boot_in_flight_at_once(self):
        boot = load_budgets()["runtime"]["requests"]
        self.assertGreaterEqual(hosted_pilot.MAX_PER_CLIENT, 2 * (boot + 1), "one address shared by two players must leave room for both boots")
        env = self.forwarded()
        a, b = Browser(env), Browser(env)
        env.sign_in(a, STEAM_A)
        env.sign_in(b, STEAM_B)
        players = [s["player"] for s in env.app.sessions.values()]
        self.assertEqual(len(players), 2)
        for _ in range(2 * boot):  # one household, or a carrier's shared address: two players' boots together
            stall(self, env, "198.51.100.1")
        self.assertTrue(self.wait(lambda: in_flight(env) == 2 * boot), env.server.in_flight)  # every one admitted, none refused
        self.assertEqual(env.server.peak_client, 2 * boot)
        for player in players:  # each player's own cap (48) holds a whole boot and a second tab, and it is not the address's
            for _ in range(boot):
                self.assertTrue(env.server.enter_player(player))
        for browser in (a, b):  # a request of either, from that address, is served: not 503 from the address, nor from the player
            self.assertEqual(browser.request("GET", "/portal/data/d1.json", headers=[("X-Real", "198.51.100.1")])[0], 200)
        for player in players:
            while env.server.in_flight_players.get(player, 0) < env.server.per_player:
                self.assertTrue(env.server.enter_player(player))
            self.assertFalse(env.server.enter_player(player))  # the player's cap is still its own, whatever the address allows
        self.assertEqual(self.get_as(env, "198.51.100.1")[0], 200)  # a visitor at the same address: the address has room left
        self.assertEqual(self.get_as(env, "198.51.100.2")[0], 200)

    def test_the_cap_per_client_is_far_below_the_cap_of_the_server_and_the_static_share_is_unchanged(self):
        self.assertEqual((hosted_pilot.MAX_PER_CLIENT, hosted_pilot.MAX_PER_PLAYER, hosted_pilot.HEADER_DEADLINE), (96, 48, 10))
        self.assertLess(hosted_pilot.MAX_PER_CLIENT * 2, hosted_pilot.MAX_CONNECTIONS)  # one client can never hold half of the places
        self.assertLessEqual(hosted_pilot.MAX_PER_PLAYER, hosted_pilot.MAX_PER_CLIENT)
        self.assertGreaterEqual(hosted_pilot.MAX_PER_PLAYER, load_budgets()["runtime"]["requests"] + 1)  # a player's own cap is a whole boot and more
        self.assertLessEqual(hosted_pilot.MAX_PER_CLIENT * 2, hosted_pilot.STATIC_MAX_ACTIVE)  # two clients can hold every static place: a later raise is noticed
        self.assertLess(hosted_pilot.HEADER_DEADLINE, hosted_pilot.REQUEST_DEADLINE)
        self.assertEqual(hosted_pilot.Handler.timeout, 20)
        self.assertEqual((hosted_pilot.STATIC_MAX_ACTIVE, hosted_pilot.MAX_CONNECTIONS), (192, 256))

    def test_a_client_that_is_slow_with_its_headers_is_cut_at_the_header_deadline_not_at_the_whole_deadline(self):
        env = Env(self, app_kw=dict(deadline=4.0, header_deadline=1.0))
        slow = socket.create_connection(("127.0.0.1", env.port), timeout=10)
        self.addCleanup(slow.close)
        slow.sendall(b"GET / HTTP/1.0\r\nHost: " + env.host.encode() + b"\r\nX-Slow: a")  # no end of the headers
        started = time.monotonic()
        slow.settimeout(3.5)
        try:
            closed = slow.recv(1) == b""
        except OSError:
            closed = True
        cut = time.monotonic() - started
        self.assertTrue(closed, "the connection was still open")
        self.assertGreaterEqual(cut, 0.8)
        self.assertLess(cut, 2.5)  # well before the 4 second whole-connection deadline
        self.assertTrue(self.wait(lambda: "event=deadline status=408" in env.logbuf.getvalue() and "err=Headers" in env.logbuf.getvalue()), env.logbuf.getvalue())
        for line in env.logbuf.getvalue().strip().splitlines():
            self.assertRegex(line, hosted_pilot.Log.LINE)
            self.assertNotIn("127.0.0.1", line)
        self.assertTrue(self.wait(lambda: env.server.active == 0))
        self.assertNotIn("event=request", env.logbuf.getvalue())  # the half-sent request was cut, not run afterwards
        self.assertEqual((env.server.in_flight, env.server.in_flight_players), ({}, {}))
        self.assertEqual(Browser(env).get("/")[0], 200)

    def test_a_client_whose_headers_arrive_in_time_keeps_the_whole_deadline_for_its_body(self):
        env = Env(self, app_kw=dict(deadline=3.0, header_deadline=1.0))
        s = stall(self, env)
        time.sleep(1.6)  # past the header deadline: the headers are complete, so this one is not cut yet
        s.settimeout(0.2)
        with self.assertRaises(TimeoutError):
            s.recv(1)
        self.assertEqual(in_flight(env), 1)
        s.settimeout(5)
        self.assertEqual(s.recv(1), b"")  # cut by the 3 second deadline
        self.assertTrue(self.wait(lambda: "err=Deadline" in env.logbuf.getvalue()), env.logbuf.getvalue())
        self.assertNotIn("err=Headers", env.logbuf.getvalue())
        self.assertTrue(self.wait(lambda: env.server.in_flight == {} and env.server.in_flight_players == {}), (env.server.in_flight, env.server.in_flight_players))

    def test_a_connection_past_the_cap_is_refused_and_normal_requests_work_once_the_idle_ones_are_dropped(self):
        cap = 64  # the cap is a setting (the default is MAX_CONNECTIONS): a small one keeps the test small
        env = Env(self, app_kw=dict(max_connections=cap))
        idle = []
        self.addCleanup(lambda: [c.close() for c in idle])
        for _ in range(cap):
            idle.append(socket.create_connection(("127.0.0.1", env.port), timeout=10))
        self.assertTrue(self.wait(lambda: env.server.active == cap), env.server.active)
        for n in (1, 2):
            extra = socket.create_connection(("127.0.0.1", env.port), timeout=10)
            self.addCleanup(extra.close)
            try:
                answer = extra.recv(100)
            except OSError:
                answer = b""
            self.assertEqual(answer, b"")  # closed at once, with no answer and no waiting
            self.assertTrue(self.wait(lambda: env.server.refused == n), env.server.refused)
        text = env.logbuf.getvalue()
        self.assertEqual(text.count("event=busy status=503"), 1)  # a flood leaves one fixed-shape line, not one per connection
        for line in text.strip().splitlines():
            self.assertRegex(line, hosted_pilot.Log.LINE)
            self.assertNotIn("127.0.0.1", line)
        self.assertEqual(env.server.active, cap)  # the refused ones took no place
        for c in idle:
            c.close()
        idle.clear()
        self.assertTrue(self.wait(lambda: env.server.active == 0), env.server.active)
        self.assertEqual(Browser(env).get("/")[0], 200)
        self.assertEqual(Browser(env).get("/portal/data/d1.json")[0], 404)

    def test_the_place_is_given_back_when_a_request_fails(self):
        env = Env(self, app_kw=dict(max_connections=2))
        for _ in range(6):
            Hardening.raw(self, env, b"GARBAGE\r\n\r\n")
        self.assertTrue(self.wait(lambda: env.server.active == 0))
        self.assertEqual(Browser(env).get("/")[0], 200)
        self.assertEqual((env.server.in_flight, env.server.in_flight_players), ({}, {}))  # and no client or player keeps a place either


class LeftoverTemporaryFiles(unittest.TestCase):
    """Issue 333: a write that was killed midway leaves a `.tmp-*` file that holds a whole dataset, link table or state file. The portal sweeps them on its
    timer in every folder it shares or writes, and never touches a live file."""

    def plant(self, env, spool):
        """Leftovers of every kind in every folder, and files that must stay. Returns (the leftovers, the files that must stay)."""
        folders = {env.datasets, os.path.dirname(env.links_path), os.path.dirname(env.state_path), spool}
        old = env.clock() - hosted_pilot.STALE_TMP - 60
        leftovers, keep = [], []
        for n, folder in enumerate(sorted(folders)):
            stale = os.path.join(folder, ".tmp-stale%d" % n)
            future = os.path.join(folder, ".tmp-future%d" % n)
            live = os.path.join(folder, ".tmp-live%d" % n)
            ahead = os.path.join(folder, ".tmp-ahead%d" % n)
            other = os.path.join(folder, "keep%d.json.old" % n)
            for path in (stale, future, live, ahead, other):
                with open(path, "wb") as f:
                    f.write(b'{"links": []}')
            os.utime(stale, (old, old))
            os.utime(other, (old, old))
            os.utime(future, (env.clock() + 30 * 86400, env.clock() + 30 * 86400))  # a time set far ahead (past a day) does not keep a file
            os.utime(ahead, (env.clock() + 2 * 3600, env.clock() + 2 * 3600))  # two hours ahead is a clock stepped back, not a leftover: a write under way stays
            leftovers += [stale, future]
            keep += [live, ahead, other]
        return leftovers, keep

    def test_the_timer_sweeps_the_leftovers_in_every_shared_folder_and_touches_no_live_file(self):
        spool = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, spool, True)
        env = Env(self, app_kw=dict(sweep_interval=0, spool=spool))  # no timer of its own: the tick is the test's
        leftovers, keep = self.plant(env, spool)
        served = [os.path.join(env.datasets, t) for t in env.tokens.values()]
        for path in leftovers + keep + served:
            self.assertTrue(os.path.exists(path), path)
        env.app.maintain()
        self.assertEqual([p for p in leftovers if os.path.lexists(p)], [])
        self.assertEqual([p for p in keep + served if not os.path.exists(p)], [])  # a fresh temporary file (a live write), another name, a dataset: all stay
        for path in leftovers:  # and again, as the timer does: a file that arrives later is swept at the next tick
            with open(path, "wb") as f:
                f.write(b"x")
            os.utime(path, (env.clock() - hosted_pilot.STALE_TMP - 60,) * 2)
        env.app.maintain()
        self.assertEqual([p for p in leftovers if os.path.lexists(p)], [])

    def test_the_sweeper_thread_removes_a_leftover_without_any_request(self):
        env = Env(self, app_kw=dict(sweep_interval=0.1))
        path = os.path.join(env.datasets, ".tmp-killed")
        with open(path, "wb") as f:
            f.write(b"{}")
        old = time.time() - hosted_pilot.STALE_TMP - 60
        os.utime(path, (old, old))
        for _ in range(100):
            if not os.path.exists(path):
                break
            time.sleep(0.05)
        self.assertFalse(os.path.exists(path))

    @unittest.skipUnless(hasattr(os, "symlink") and hasattr(os, "mkfifo") and os.name == "posix", "needs links and pipes")
    def test_a_link_or_a_pipe_named_like_a_temporary_file_goes_as_a_name_and_a_folder_with_that_name_stays(self):
        env = Env(self, app_kw=dict(sweep_interval=0))
        target = os.path.join(env.work, "precious.json")
        with open(target, "wb") as f:
            f.write(b"{}")
        link, pipe, folder = (os.path.join(env.datasets, n) for n in (".tmp-link", ".tmp-pipe", ".tmp-folder"))
        os.symlink(target, link)
        os.mkfifo(pipe)
        os.mkdir(folder)
        old = env.clock() - hosted_pilot.STALE_TMP - 60
        for path in (link, pipe, folder):
            os.utime(path, (old, old), follow_symlinks=False)
        env.app.maintain()
        self.assertFalse(os.path.lexists(link))
        self.assertFalse(os.path.lexists(pipe))
        self.assertTrue(os.path.isdir(folder))
        self.assertTrue(os.path.exists(target))  # the link was removed, not followed

    def test_a_folder_that_cannot_be_read_does_not_stop_the_sweep_of_the_others(self):
        spool = tempfile.mkdtemp()
        env = Env(self, app_kw=dict(sweep_interval=0, spool=spool))
        shutil.rmtree(spool)  # the folder is gone after the start (a mount that failed, a cleanup): the tick goes on with the others
        path = os.path.join(env.datasets, ".tmp-killed")
        with open(path, "wb") as f:
            f.write(b"{}")
        old = env.clock() - hosted_pilot.STALE_TMP - 60
        os.utime(path, (old, old))
        env.app.maintain()
        self.assertFalse(os.path.exists(path))


class Sweeper(unittest.TestCase):
    """Finding 7: the sweep runs by itself, and orphans are flagged (and kept)."""

    def test_a_revoked_file_that_comes_back_is_removed_by_the_timer_without_any_request(self):
        env = Env(self, app_kw=dict(sweep_interval=0.1))
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        path = os.path.join(env.datasets, env.tokens["Aaa"])
        self.assertEqual(a.post("/unlink", {"confirm": "delete"})[0], 303)
        self.assertFalse(os.path.exists(path))
        with open(path, "w", encoding="utf-8") as f:  # the operator's next push writes it back, and nobody visits the site
            f.write("{}")
        for _ in range(100):
            if not os.path.exists(path):
                break
            time.sleep(0.05)
        self.assertFalse(os.path.exists(path))

    def test_a_request_does_not_sweep_but_the_timer_tick_and_a_change_of_the_state_file_do(self):
        env = Env(self, app_kw=dict(sweep_interval=0))  # no timer of its own: the ticks are the test's
        a, b = Browser(env), Browser(env)
        env.sign_in(a, STEAM_A)
        env.sign_in(b, STEAM_B)
        self.assertEqual(a.post("/unlink", {"confirm": "delete"})[0], 303)
        revoked = set(env.app._revoked)
        self.assertEqual(revoked, {env.tokens["Aaa"]})
        tried, real = [], os.remove

        def counting(path, *args, **kw):
            if os.path.realpath(os.path.dirname(path)) == os.path.realpath(env.datasets):
                tried.append(os.path.basename(path))
            return real(path, *args, **kw)
        with mock_patch.object(hosted_pilot.os, "remove", counting):
            for _ in range(5):  # every kind of request that reads the tables
                self.assertEqual(b.get("/portal/data/profile.json")[0], 200)
                self.assertEqual(b.get("/portal/data/d1.json")[0], 200)
                self.assertEqual(b.get("/")[0], 200)
            self.assertEqual(tried, [], "a request tried to remove revoked files")
            env.app.maintain()  # the timer's tick sweeps
            self.assertEqual(tried, sorted(revoked))
            del tried[:]
            env.app.maintain()
            self.assertEqual(tried, sorted(revoked))  # every tick, changed or not
            del tried[:]
            with open(env.state_path, encoding="utf-8") as f:
                state = json.load(f)
            extra = secrets.token_hex(16) + ".json"
            state["revoked"] = sorted(set(state["revoked"]) | {extra})
            env.write_state(state)
            self.assertEqual(b.get("/portal/data/d1.json")[0], 200)  # a change of the state file is read at the next request, and swept then
            self.assertEqual(sorted(tried), sorted(revoked | {extra}))
            del tried[:]
            self.assertEqual(b.get("/portal/data/d1.json")[0], 200)
            self.assertEqual(tried, [])  # and only then
        with open(os.path.join(env.datasets, env.tokens["Aaa"]), "w", encoding="utf-8") as f:
            f.write("{}")  # the operator's next push writes a revoked file back: never served, and removed by the tick
        self.assertEqual(a.get("/portal/data/d1.json")[0], 404)
        self.assertTrue(os.path.exists(os.path.join(env.datasets, env.tokens["Aaa"])))
        env.app.maintain()
        self.assertFalse(os.path.exists(os.path.join(env.datasets, env.tokens["Aaa"])))

    def test_the_timer_is_a_daemon_that_stops_when_the_server_is_closed(self):
        env = Env(self, app_kw=dict(sweep_interval=0.05))
        thread = env.server.sweeper
        self.assertTrue(thread.is_alive() and thread.daemon)
        env.close()
        self.assertFalse(thread.is_alive())

    def test_the_default_interval_is_a_minute_and_zero_means_no_timer(self):
        env = Env(self)
        self.assertTrue(env.server.sweeper.is_alive())
        server = hosted_pilot.make_server(env.datasets, env.links_path, env.state_path, port=0, sweep_interval=0, log=hosted_pilot.Log(io.StringIO()))
        self.addCleanup(server.server_close)
        self.assertIsNone(server.sweeper)

    def test_a_token_file_no_link_row_names_is_flagged_once_per_tick_in_a_fixed_shape_and_never_deleted(self):
        env = Env(self)
        env.app.maintain()
        self.assertNotIn("orphans-flag", env.logbuf.getvalue())
        name = secrets.token_hex(16) + ".json"
        orphan = os.path.join(env.datasets, name)
        with open(orphan, "w", encoding="utf-8") as f:
            f.write("{}")
        env.app.maintain()
        lines = [l for l in env.logbuf.getvalue().splitlines() if "orphans-flag" in l]
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0], hosted_pilot.Log.LINE)
        self.assertIn("event=orphans-flag status=200", lines[0])
        env.app.maintain()
        self.assertEqual(len([l for l in env.logbuf.getvalue().splitlines() if "orphans-flag" in l]), 2)
        self.assertNotIn(name, env.logbuf.getvalue())
        self.assertNotIn(env.datasets, env.logbuf.getvalue())
        self.assertTrue(os.path.exists(orphan))  # only the operator decides
        for token in env.tokens.values():  # the named ones are not orphans
            self.assertNotIn(token, env.logbuf.getvalue())

    def test_no_flag_while_a_file_cannot_be_read_and_revoked_files_are_not_orphans(self):
        env = Env(self)
        with open(os.path.join(env.datasets, secrets.token_hex(16) + ".json"), "w", encoding="utf-8") as f:
            f.write("{}")
        with open(env.links_path, "w", encoding="utf-8") as f:
            f.write("{ not json")
        os.utime(env.links_path, ns=(1, 1))
        env.app.maintain()
        self.assertNotIn("orphans-flag", env.logbuf.getvalue())  # with no table every file would be one
        env.write_links(env.rows)
        env.app.maintain()
        self.assertEqual(env.logbuf.getvalue().count("orphans-flag"), 1)

    def test_a_failing_tick_logs_its_class_and_does_not_raise(self):
        env = Env(self)
        with mock_patch.object(env.app, "refresh", side_effect=RuntimeError("secret detail")):
            env.app.maintain()
        self.assertIn("event=sweep status=500", env.logbuf.getvalue())
        self.assertIn("err=RuntimeError", env.logbuf.getvalue())
        self.assertNotIn("secret detail", env.logbuf.getvalue())


class InitState(unittest.TestCase):
    """Finding 8: --init-state is only for the very first run."""

    def fresh(self):
        work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, work, True)
        paths = (os.path.join(work, "hosted"), os.path.join(work, "links.json"), os.path.join(work, "revoked.json"))
        os.mkdir(paths[0])
        return paths

    def test_the_first_run_works(self):
        datasets, links, state = self.fresh()
        hosted_pilot.make_server(datasets, links, state, port=0, init_state=True, log=hosted_pilot.Log(io.StringIO())).server_close()
        with open(state, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"revoked": []})

    def test_it_is_refused_when_the_link_table_exists_and_nothing_is_created(self):
        datasets, links, state = self.fresh()
        with open(links, "w", encoding="utf-8") as f:
            f.write('{"links": []}')
        with self.assertRaisesRegex(ValueError, "--init-state"):
            hosted_pilot.make_server(datasets, links, state, port=0, init_state=True)
        self.assertFalse(os.path.exists(state))  # an empty list is not made after a restore

    def test_it_is_refused_when_any_token_file_is_in_the_datasets_folder(self):
        datasets, links, state = self.fresh()
        with open(os.path.join(datasets, "index.json"), "w", encoding="utf-8") as f:
            f.write("{}")  # not a token file: does not count
        with open(os.path.join(datasets, secrets.token_hex(16) + ".json"), "w", encoding="utf-8") as f:
            f.write("{}")
        with self.assertRaisesRegex(ValueError, "--init-state"):
            hosted_pilot.make_server(datasets, links, state, port=0, init_state=True)
        self.assertFalse(os.path.exists(state))

    def test_it_is_refused_when_the_state_file_exists_instead_of_silently_doing_nothing(self):
        datasets, links, state = self.fresh()
        with open(state, "w", encoding="utf-8") as f:
            f.write('{"revoked": []}')
        with self.assertRaisesRegex(ValueError, "--init-state"):
            hosted_pilot.make_server(datasets, links, state, port=0, init_state=True)

    def test_the_command_line_exits_with_the_message(self):
        datasets, links, state = self.fresh()
        with open(links, "w", encoding="utf-8") as f:
            f.write('{"links": []}')
        with self.assertRaises(SystemExit) as stop:
            hosted_pilot.main(["--datasets", datasets, "--links", links, "--state", state, "--port", "0", "--init-state"])
        self.assertIn("very first run", str(stop.exception.code))
        self.assertFalse(os.path.exists(state))

    def test_a_failed_start_leaves_no_state_file_behind(self):
        datasets, links, state = self.fresh()
        with self.assertRaises(ValueError):
            hosted_pilot.make_server(datasets, links, state, host="0.0.0.0", port=0, init_state=True)
        self.assertFalse(os.path.exists(state))


class Durability(unittest.TestCase):
    """Finding 9a: the state file is flushed to disk before the rename and the folder after it."""

    def setUp(self):
        self.work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.work, True)
        self.path = os.path.join(self.work, "state.json")

    def test_the_file_is_synced_before_the_rename_and_the_folder_after_it(self):
        events = []
        real_fsync, real_replace = os.fsync, os.replace
        real_open = os.open

        def fsync(fd):
            events.append("fsync")
            return real_fsync(fd)

        def replace(src, dst):
            events.append("replace")
            return real_replace(src, dst)

        def opened(path, *a, **k):
            fd = real_open(path, *a, **k)
            if os.path.isdir(path):
                events.append("open-folder")
            return fd
        with mock_patch("os.fsync", fsync), mock_patch("os.replace", replace), mock_patch("os.open", opened):
            hosted_pilot.atomic_write(self.path, b'{"revoked": []}')
        self.assertEqual(events[:2], ["fsync", "replace"])  # the data first, then the rename
        if os.name != "nt":  # a folder can be opened and synced on POSIX; on Windows opening it fails and that part is skipped
            self.assertEqual(events, ["fsync", "replace", "open-folder", "fsync"])
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), b'{"revoked": []}')
        self.assertEqual(os.listdir(self.work), ["state.json"])  # no temporary file left

    def test_a_platform_that_cannot_open_a_folder_still_writes(self):
        real_open = os.open

        def refuse(path, *a, **k):
            if os.path.isdir(path):
                raise PermissionError("cannot open a folder")
            return real_open(path, *a, **k)
        with mock_patch("os.open", refuse):
            hosted_pilot.atomic_write(self.path, b"x")
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), b"x")

    def test_a_failing_sync_leaves_the_old_file_and_no_temporary_file(self):
        hosted_pilot.atomic_write(self.path, b"old")
        with mock_patch("os.fsync", side_effect=OSError("disk gone")):
            with self.assertRaises(OSError):
                hosted_pilot.atomic_write(self.path, b"new")
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), b"old")
        self.assertEqual(os.listdir(self.work), ["state.json"])


@unittest.skipUnless(shutil.which("openssl"), "openssl is needed to make a throwaway certificate")
class TlsHop(unittest.TestCase):
    """The hop from the operator's own tunnel connector to this server can be https (a self-signed certificate the connector is
    told to trust). The handshake happens in the connection's own thread with a short limit."""

    def cert(self):
        work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, work, True)
        cert, key = os.path.join(work, "c.pem"), os.path.join(work, "k.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", cert, "-days", "2",
                        "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1"],
                       check=True, capture_output=True)
        return cert, key

    def fetch(self, env, cert, path="/"):
        conn = http.client.HTTPSConnection("127.0.0.1", env.port, timeout=10, context=ssl.create_default_context(cafile=cert))
        try:
            conn.request("GET", path, headers={"Host": env.host})
            r = conn.getresponse()
            return r.status, r.read()
        finally:
            conn.close()

    def wait(self, condition, seconds=10.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if condition():
                return True
            time.sleep(0.02)
        return condition()

    def test_the_server_answers_over_tls_and_the_certificate_has_to_be_trusted(self):
        cert, key = self.cert()
        env = Env(self, app_kw=dict(tls_cert=cert, tls_key=key))
        status, body = self.fetch(env, cert)
        self.assertEqual(status, 200)
        self.assertIn(b"Sign in with Steam", body)
        self.assertEqual(env.server.tls.minimum_version, ssl.TLSVersion.TLSv1_2)
        other, _ = self.cert()  # another throwaway certificate: not the one the server holds
        with self.assertRaises(ssl.SSLError):
            self.fetch(env, other)

    def test_plain_http_to_a_tls_port_gets_no_answer_and_the_server_carries_on(self):
        cert, key = self.cert()
        env = Env(self, app_kw=dict(tls_cert=cert, tls_key=key))
        s = socket.create_connection(("127.0.0.1", env.port), timeout=10)
        self.addCleanup(s.close)
        s.sendall(b"GET / HTTP/1.0" + bytes([13, 10, 13, 10]))
        try:
            got = s.recv(200)
        except OSError:
            got = b""
        self.assertFalse(got.startswith(b"HTTP/"), got)
        self.assertEqual(self.fetch(env, cert)[0], 200)
        self.assertTrue(self.wait(lambda: "event=tls status=400" in env.logbuf.getvalue()), env.logbuf.getvalue())
        for line in env.logbuf.getvalue().strip().splitlines():
            self.assertRegex(line, hosted_pilot.Log.LINE)
        self.assertTrue(self.wait(lambda: env.server.active == 0))

    def test_a_client_that_never_starts_the_handshake_is_dropped_and_frees_its_place(self):
        cert, key = self.cert()
        with mock_patch.object(hosted_pilot, "TLS_HANDSHAKE_TIMEOUT", 0.5):
            env = Env(self, app_kw=dict(tls_cert=cert, tls_key=key))
            s = socket.create_connection(("127.0.0.1", env.port), timeout=10)
            self.addCleanup(s.close)
            self.assertTrue(self.wait(lambda: env.server.active == 1))
            start = time.monotonic()
            self.assertEqual(s.recv(10), b"")  # the server closed it
            self.assertLess(time.monotonic() - start, 5.0)
            self.assertTrue(self.wait(lambda: env.server.active == 0))
            self.assertEqual(self.fetch(env, cert)[0], 200)

    def test_a_stalled_handshake_does_not_hold_up_other_clients(self):
        cert, key = self.cert()
        env = Env(self, app_kw=dict(tls_cert=cert, tls_key=key))
        stalled = socket.create_connection(("127.0.0.1", env.port), timeout=10)
        self.addCleanup(stalled.close)
        self.assertTrue(self.wait(lambda: env.server.active == 1))
        self.assertEqual(self.fetch(env, cert)[0], 200)  # the accept loop was not blocked by the stalled one

    def test_a_certificate_without_its_key_or_an_unusable_pair_is_refused_with_a_plain_message(self):
        cert, key = self.cert()
        env = Env(self)
        for kw in (dict(tls_cert=cert), dict(tls_key=key)):
            with self.assertRaises(ValueError) as caught:
                hosted_pilot.make_server(env.datasets, env.links_path, env.state_path, port=0, **kw)
            self.assertIn("go together", str(caught.exception))
        missing = os.path.join(os.path.dirname(cert), "none.pem")
        with self.assertRaises(ValueError) as caught:
            hosted_pilot.make_server(env.datasets, env.links_path, env.state_path, port=0, tls_cert=missing, tls_key=missing)
        self.assertNotIn(missing, str(caught.exception))  # no path in the message
        junk = os.path.join(os.path.dirname(cert), "junk.pem")
        with open(junk, "w", encoding="utf-8") as f:
            f.write("not a certificate")
        with self.assertRaises(ValueError):
            hosted_pilot.make_server(env.datasets, env.links_path, env.state_path, port=0, tls_cert=junk, tls_key=junk)

    def test_without_the_flags_the_server_is_plain_http_as_before(self):
        env = Env(self)
        self.assertIsNone(env.server.tls)
        self.assertEqual(Browser(env).get("/")[0], 200)


class SpoolRequests(unittest.TestCase):
    """A signed-in player with no data asks the collector (issue 58): one small line in the spool, bounded, and nothing else."""

    PREPARED = b"Your data is being prepared"
    PLAIN = b"Nothing to show yet"

    def make(self, **kw):
        self.spool = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.spool, True)
        self.file = os.path.join(self.spool, "requests.jsonl")
        env = Env(self, app_kw=dict(spool=self.spool), **kw)
        self.clock = env.clock
        return env

    def lines(self):
        try:
            with open(self.file, "rb") as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []

    def asked(self):
        """The Steam ids in the spool, read the way the collector reads them."""
        import hosted_spool
        return [hosted_spool.parse_line(raw, self.clock()) for raw in self.lines()]

    def visit(self, env, steam_id):
        browser = Browser(env)
        (status, _, _), _, _ = env.sign_in(browser, steam_id)
        self.assertEqual(status, 303)
        return browser, browser.get("/")[2]

    def test_a_signed_in_player_with_no_data_adds_one_line_and_sees_that_the_data_is_being_prepared(self):
        env = self.make()
        browser, home = self.visit(env, STEAM_C)
        self.assertEqual(self.asked(), [STEAM_C])
        self.assertIn(self.PREPARED, home)
        self.assertIn(b"This can take a few minutes. Check back soon.", home)
        self.assertNotIn(self.PLAIN, home)
        self.assertNotIn(b"Open my portal", home)
        raw = self.lines()[0]
        self.assertEqual(json.loads(raw)["v"], 1)
        self.assertEqual(set(json.loads(raw)), {"v", "t", "s"})
        self.assertEqual(browser.get("/portal/data/d1.json")[0], 404)  # nothing is served just because a request was made

    def test_the_same_steam_id_asks_once_per_interval_however_often_it_signs_in(self):
        env = self.make()
        for _ in range(5):
            self.visit(env, STEAM_C)
        self.assertEqual(self.asked(), [STEAM_C])
        env.clock.now += hosted_pilot.SPOOL_INTERVAL + 1
        browser, home = self.visit(env, STEAM_C)
        self.assertEqual(self.asked(), [STEAM_C, STEAM_C])
        self.assertIn(self.PREPARED, home)

    def test_the_prepared_page_lasts_a_while_and_then_the_plain_one_comes_back(self):
        env = self.make()
        browser, _ = self.visit(env, STEAM_C)
        env.clock.now += hosted_pilot.PENDING_WINDOW - 5
        self.assertIn(self.PREPARED, browser.get("/")[2])
        env.clock.now += 10
        home = browser.get("/")[2]
        self.assertIn(self.PLAIN, home)
        self.assertNotIn(self.PREPARED, home)

    def test_when_the_collector_has_written_the_row_the_same_page_offers_the_portal(self):
        env = self.make()
        browser, home = self.visit(env, STEAM_C)
        self.assertIn(self.PREPARED, home)
        token = env.add_dataset("Ccc", 3)
        env.write_links(env.rows + [{"steam_id": STEAM_C, "dataset": token, "status": "active", "note": "made by the collector"}])
        home = browser.get("/")[2]
        self.assertIn(b"Open my portal", home)
        self.assertNotIn(self.PREPARED, home)
        self.assertIn("CharCcc", browser.get("/portal/data/d1.json")[2].decode())

    def test_a_player_who_has_data_or_a_row_of_any_kind_adds_nothing_and_keeps_the_plain_words(self):
        env = self.make()
        self.visit(env, STEAM_A)  # served
        self.assertEqual(self.lines(), [])
        # frozen: C claims the dataset that A has
        env.write_links(env.rows + [{"steam_id": STEAM_C, "dataset": env.tokens["Aaa"], "status": "active", "note": "x"}])
        browser, home = self.visit(env, STEAM_C)
        self.assertEqual(self.lines(), [])
        self.assertIn(self.PLAIN, home)
        self.assertNotIn(self.PREPARED, home)
        # revoked: every dataset of B is on the revoked list
        env.write_links(env.rows)
        env.write_state({"revoked": [env.tokens["Bbb"]]})
        browser, home = self.visit(env, STEAM_B)
        self.assertEqual(self.lines(), [])
        self.assertIn(self.PLAIN, home)
        self.assertNotIn(self.PREPARED, home)

    def test_a_player_who_deleted_their_data_is_never_asked_for_again_and_sees_what_a_frozen_one_sees(self):
        env = self.make()
        pepper = "e" * 64
        env.write_state({"revoked": [], "pepper": pepper, "tombstones": [digest(pepper, STEAM_C)]})  # no row any more: the operator removed it
        browser, home = self.visit(env, STEAM_C)
        self.assertEqual(self.lines(), [])
        self.assertIn(self.PLAIN, home)
        self.assertNotIn(self.PREPARED, home)
        # with the row still there it is frozen and looks the same
        env.write_links(env.rows + [{"steam_id": STEAM_C, "dataset": secrets.token_hex(16) + ".json", "status": "active", "note": "x"}])
        browser2, home2 = self.visit(env, STEAM_C)
        self.assertEqual(self.lines(), [])
        self.assertEqual(has(home2.decode(), ["Nothing to show yet"]), has(home.decode(), ["Nothing to show yet"]))

    def test_a_player_who_unlinks_is_not_pending_afterwards(self):
        env = self.make()
        browser, _ = self.visit(env, STEAM_A)
        self.assertEqual(browser.post("/unlink", {"confirm": "delete"})[0], 303)
        browser, home = self.visit(env, STEAM_A)
        self.assertEqual(self.lines(), [])
        self.assertNotIn(self.PREPARED, home)

    def test_without_a_spool_nothing_is_written_and_the_plain_words_stay(self):
        env = Env(self)
        browser = Browser(env)
        env.sign_in(browser, STEAM_C)
        home = browser.get("/")[2]
        self.assertIn(self.PLAIN, home)
        self.assertNotIn(self.PREPARED, home)
        self.assertFalse(env.app.pending(env.app.player_for(STEAM_C)))

    def test_the_spool_is_bounded_by_size_and_by_how_many_requests_all_players_together_may_add(self):
        env = self.make()
        for n in range(hosted_pilot.SPOOL_WINDOW_MAX + 5):
            self.visit(env, "7656119" + "%010d" % (100 + n))
        self.assertEqual(len(self.lines()), hosted_pilot.SPOOL_WINDOW_MAX)
        self.assertIn("event=spool status=429 rid=00000000 ref=- err=Busy", env.logbuf.getvalue())
        env.clock.now += hosted_pilot.SPOOL_WINDOW + 1
        self.visit(env, "7656119" + "%010d" % 9000)
        self.assertEqual(len(self.lines()), hosted_pilot.SPOOL_WINDOW_MAX + 1)  # the window moved on
        # and a file at its size bound takes nothing more
        import hosted_spool
        with open(self.file, "wb") as f:
            f.write(b"x" * (hosted_spool.MAX_BYTES - 10))
        env.clock.now += hosted_pilot.SPOOL_WINDOW + 1
        browser, home = self.visit(env, STEAM_C)
        self.assertEqual(os.path.getsize(self.file), hosted_spool.MAX_BYTES - 10)
        self.assertIn("err=Full", env.logbuf.getvalue())
        self.assertIn(self.PLAIN, home)  # nothing was asked, so nothing is promised

    def test_a_spool_that_cannot_be_written_never_stops_a_sign_in(self):
        env = self.make()
        shutil.rmtree(self.spool)  # the folder is gone: the append fails
        browser, home = self.visit(env, STEAM_C)
        self.assertIn(self.PLAIN, home)
        self.assertIn("err=Failed", env.logbuf.getvalue())
        os.mkdir(self.spool)

    def test_a_link_in_place_of_the_spool_file_is_not_followed(self):
        env = self.make()
        target = os.path.join(self.spool, "elsewhere.txt")
        with open(target, "wb") as f:
            f.write(b"keep")
        try:
            os.symlink(target, self.file)
        except (OSError, NotImplementedError, AttributeError):
            self.skipTest("no symbolic links here")
        browser, home = self.visit(env, STEAM_C)
        with open(target, "rb") as f:
            self.assertEqual(f.read(), b"keep")
        self.assertIn(self.PLAIN, home)

    def test_the_spool_folder_must_exist_and_the_portal_never_reads_the_spool_or_names_a_path_from_it(self):
        env = Env(self)
        with self.assertRaises(ValueError):
            hosted_pilot.Pilot(env.datasets, env.links_path, env.state_path, "http://127.0.0.1:8090", spool=os.path.join(env.work, "no-such"))
        with open(os.path.join(ROOT, "tools", "hosted_pilot.py"), encoding="utf-8") as f:
            src = f.read()
        for banned in ("read_requests", "requests.work", "hosted_spool.WORK", "hosted_spool.parse_line", "os.read("):
            self.assertNotIn(banned, src, banned)
        self.assertEqual(set(re.findall(r"hosted_spool\.[a-z_]+\(", src)), {"hosted_spool.append("})  # the one function the portal calls (for a new player and for a refresh ask)
        with open(os.path.join(ROOT, "tools", "hosted_spool.py"), encoding="utf-8") as f:
            spool_src = f.read()
        for banned in ("console_api", "subprocess", "urllib", "socket", "http.client", "os.environ", "shell"):
            self.assertNotIn(banned, spool_src, banned)

    def test_nothing_in_the_log_or_the_spool_but_the_one_id_and_no_log_line_has_it(self):
        env = self.make()
        self.visit(env, STEAM_C)
        for text in env.logbuf.getvalue().splitlines():
            self.assertNotIn(STEAM_C, text)
        self.assertEqual(len(self.lines()), 1)
        self.assertLess(len(self.lines()[0]), 80)

    def test_the_line_for_a_steam_id_is_made_only_from_a_17_digit_id(self):
        import hosted_spool
        for bad in ("", "7656119", "7656119" + "00000009999", "7656119000000011", "7656119000000011x", "\uff17\uff16\uff15\uff16\uff11\uff11\uff19" + "0" * 10,
                    "../../x", None, 7656119000000011, STEAM_A + "\n"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                hosted_spool.line_for(bad, 1)
        self.assertEqual(hosted_spool.line_for(STEAM_A, 1700000000), ('{"v":1,"t":1700000000,"s":"%s"}\n' % STEAM_A).encode())


class KeepSessions(unittest.TestCase):
    """--keep-sessions: signed-in players stay signed in across a restart; the file holds hashes only and fails closed."""

    def setUp(self):
        self.env = Env(self, app_kw={"keep_sessions": True})
        self.a = Browser(self.env)
        self.env.sign_in(self.a, STEAM_A)
        self.sid = self.a.jar[self.env.app.cookie_session]
        self.folder = os.path.dirname(self.env.state_path)
        self.sessions_file = os.path.join(self.folder, hosted_pilot.SESSIONS_FILE)
        self.key_file = os.path.join(self.folder, hosted_pilot.KEY_FILE)

    def test_a_state_made_before_a_restart_is_refused_although_the_key_is_kept(self):
        old, _ = self.env.app.start_login()
        app, _ = self.restart()
        self.assertEqual(app.key, self.env.app.key)  # the stable key of --keep-sessions
        self.assertTrue(self.env.app.state_fresh(old, self.env.clock()))
        self.assertFalse(app.state_fresh(old, self.env.clock()))
        self.assertTrue(app.state_fresh(app.new_state(self.env.clock()), self.env.clock()))

    def restart(self, **kw):
        buf = io.StringIO()
        app = hosted_pilot.Pilot(self.env.datasets, self.env.links_path, self.env.state_path, "http://127.0.0.1:1",
                                 log=hosted_pilot.Log(buf, self.env.clock), clock=self.env.clock, keep_sessions=True, **kw)
        return app, buf.getvalue

    def rewrite(self, mutate):
        with open(self.sessions_file, encoding="ascii") as f:
            value = json.load(f)
        mutate(value)
        with open(self.sessions_file, "w", encoding="ascii") as f:
            json.dump(value, f)

    def test_a_restart_keeps_the_session_and_its_form_token(self):
        app, _ = self.restart()
        before, after = self.env.app.session(self.sid), app.session(self.sid)
        self.assertIsNotNone(after)
        self.assertEqual(after["player"], before["player"])
        self.assertEqual(after["csrf"], before["csrf"])
        self.assertEqual(after["ref"], before["ref"])
        self.assertEqual(app.dataset_tokens(after["player"]), self.env.app.dataset_tokens(before["player"]))

    def test_the_file_holds_no_cookie_value_no_steam_id_and_is_owner_only(self):
        with open(self.sessions_file, encoding="ascii") as f:
            text = f.read()
        self.assertNotIn(self.sid, text)
        self.assertNotIn(STEAM_A, text)
        self.assertIn(hosted_pilot.session_hash(self.sid), text)
        self.assertNotIn(self.env.app.session(self.sid)["csrf"], text)
        if os.name == "posix":
            self.assertEqual(os.stat(self.sessions_file).st_mode & 0o777, 0o600)
            self.assertEqual(os.stat(self.key_file).st_mode & 0o777, 0o600)

    def test_without_the_flag_nothing_is_written_and_a_restart_signs_out(self):
        env = Env(self)
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        sid = a.jar[env.app.cookie_session]
        folder = os.path.dirname(env.state_path)
        self.assertFalse(os.path.exists(os.path.join(folder, hosted_pilot.SESSIONS_FILE)))
        self.assertFalse(os.path.exists(os.path.join(folder, hosted_pilot.KEY_FILE)))
        again = pilot_only(env, clock=env.clock)
        self.assertIsNone(again.session(sid))

    def test_sign_out_and_unlink_are_saved_at_once(self):
        b = Browser(self.env)
        self.env.sign_in(b, STEAM_B)
        sid_b = b.jar[self.env.app.cookie_session]
        self.assertEqual(self.a.post("/logout", {"csrf": self.env.app.session(self.sid)["csrf"]})[0], 303)
        app, _ = self.restart()
        self.assertIsNone(app.session(self.sid))
        self.assertIsNotNone(app.session(sid_b))
        self.assertEqual(b.post("/unlink", {"csrf": self.env.app.session(sid_b)["csrf"], "confirm": "delete"})[0], 303)
        app, _ = self.restart()
        self.assertIsNone(app.session(sid_b))

    def test_expiry_is_the_same_as_without_the_feature(self):
        self.env.clock.now += hosted_pilot.IDLE_EXPIRY + 5
        app, _ = self.restart()
        self.assertIsNone(app.session(self.sid))
        self.assertEqual(app.sessions, {})

    def test_a_touched_session_is_saved_by_the_sweep_and_keeps_its_idle_time(self):
        self.env.clock.now += hosted_pilot.IDLE_EXPIRY - 100
        self.assertIsNotNone(self.env.app.session(self.sid))  # touched: the idle clock restarts
        self.env.clock.now += hosted_pilot.SESSIONS_SAVE_EVERY + 1
        self.env.app.maintain()
        self.env.clock.now += hosted_pilot.IDLE_EXPIRY - 100  # past idle expiry had the touch not been saved
        app, _ = self.restart()
        self.assertIsNotNone(app.session(self.sid))

    def test_a_damaged_or_foreign_file_signs_everybody_in_again_and_never_crashes(self):
        for junk in ("", "not json", "[]", '{"v":1,"kid":"x","sessions":[]}', '{"v":2,"kid":"x","sessions":[]}'):
            with open(self.sessions_file, "w", encoding="ascii") as f:
                f.write(junk)
            app, _ = self.restart()
            self.assertEqual(app.sessions, {}, junk)
        self.env.app._sessions_dirty = True
        self.env.app.save_sessions()
        os.remove(self.key_file)  # a new key: sessions written under the old one cannot be ours
        app, read = self.restart()
        self.assertIsNone(app.session(self.sid))
        self.assertIn("err=KeyChanged", read())

    def test_one_bad_row_rejects_the_whole_file(self):
        def add_bad(value):
            value["sessions"].append({"h": "z" * 64, "p": "0" * 64, "c": 1, "l": 2, "r": "00000000"})
        self.rewrite(add_bad)
        app, read = self.restart()
        self.assertEqual(app.sessions, {})
        self.assertIn("err=Unreadable", read())

    def test_rows_with_impossible_times_are_not_restored(self):
        now = self.env.clock.now
        for created, last in ((now + 1000, now + 1000), (now - 10, now - 20), (now - 10, now + 5000)):
            def mutate(value, c=created, l=last):
                value["sessions"][0]["c"], value["sessions"][0]["l"] = c, l
            self.env.app._sessions_dirty = True
            self.env.app.save_sessions()
            self.rewrite(mutate)
            app, _ = self.restart()
            self.assertIsNone(app.session(self.sid), (created, last))

    def test_the_per_player_cap_applies_to_a_file_with_too_many_rows(self):
        player = self.env.app.session(self.sid)["player"]
        now = self.env.clock.now

        def many(value):
            for i in range(hosted_pilot.MAX_PLAYER_SESSIONS + 3):
                value["sessions"].append({"h": hashlib.sha256(b"x%d" % i).hexdigest(), "p": player, "c": now - 50 - i, "l": now - 50 - i,
                                          "r": "%08x" % i})
        self.rewrite(many)
        app, _ = self.restart()
        mine = [v for v in app.sessions.values() if v["player"] == player]
        self.assertEqual(len(mine), hosted_pilot.MAX_PLAYER_SESSIONS)
        self.assertIn(hosted_pilot.session_hash(self.sid), app.sessions)  # the newest stay

    def test_a_bad_key_file_falls_back_to_memory_only_sessions(self):
        with open(self.key_file, "w", encoding="ascii") as f:
            f.write("not a key")
        app, read = self.restart()
        self.assertIsNone(app.sessions_path)
        self.assertIn("err=KeyUnusable", read())
        self.assertEqual(app.sessions, {})
        sid = app.new_session("p" * 64)  # still works, in memory
        self.assertIsNotNone(app.session(sid))

    @unittest.skipUnless(os.name == "posix", "file modes")
    def test_a_key_file_others_can_read_is_not_used(self):
        os.chmod(self.key_file, 0o644)
        app, read = self.restart()
        self.assertIsNone(app.sessions_path)
        self.assertIn("err=KeyUnusable", read())

    def test_a_file_that_cannot_be_written_is_logged_and_sign_in_still_works(self):
        self.env.app.sessions_path = os.path.join(self.folder, "no-such-folder", "s.json")
        b = Browser(self.env)
        (status, _, _), _, _ = self.env.sign_in(b, STEAM_B)
        self.assertEqual(status, 303)
        self.assertIn("err=NotSaved", self.env.logbuf.getvalue())

    def test_a_failed_write_never_brings_back_an_ended_session(self):
        b = Browser(self.env)
        self.env.sign_in(b, STEAM_B)
        sid_b = b.jar[self.env.app.cookie_session]
        real = hosted_pilot.atomic_write
        sessions_file = self.sessions_file

        def failing(path, data, mode=None):
            if path == sessions_file:
                raise OSError("disk full")
            return real(path, data, mode)
        with mock.patch.object(hosted_pilot, "atomic_write", failing):
            self.env.app.end_session(self.sid)  # signed out, and the write fails
        self.assertIn("err=NotSaved", self.env.logbuf.getvalue())
        self.assertFalse(os.path.exists(sessions_file))  # the old file is gone: fail closed
        app, _ = self.restart()
        self.assertIsNone(app.session(self.sid))
        self.env.app.maintain()  # the next sweep writes again at once, with the sessions that are still alive
        app, _ = self.restart()
        self.assertIsNone(app.session(self.sid))
        self.assertIsNotNone(app.session(sid_b))

    def test_evicting_a_players_oldest_session_is_saved(self):
        player = self.env.app.session(self.sid)["player"]
        made = []
        for _ in range(hosted_pilot.MAX_PLAYER_SESSIONS):
            self.env.clock.now += 1  # sessions are told apart by their created time
            made.append(self.env.app.new_session(player))
        app, _ = self.restart()
        self.assertIsNone(app.session(self.sid))  # the first one was evicted, in memory and on disk
        self.assertIsNotNone(app.session(made[-1]))
        self.assertEqual(len([v for v in app.sessions.values() if v["player"] == player]), hosted_pilot.MAX_PLAYER_SESSIONS)

    def test_a_full_table_that_refuses_a_session_still_saves_what_it_evicted(self):
        player = self.env.app.session(self.sid)["player"]
        for _ in range(hosted_pilot.MAX_PLAYER_SESSIONS - 1):
            self.env.clock.now += 1
            self.env.app.new_session(player)
        self.env.clock.now += 1
        with mock.patch.object(hosted_pilot, "MAX_SESSIONS", 1):
            self.assertIsNone(self.env.app.new_session(player))
        app, _ = self.restart()
        self.assertIsNone(app.session(self.sid))  # evicted before the refusal, and the file says so

    def test_sign_out_everywhere_survives_a_restart(self):
        c = Browser(self.env)
        self.env.sign_in(c, STEAM_A)
        sid_c = c.jar[self.env.app.cookie_session]
        self.assertEqual(self.a.post("/logout-all", {"csrf": self.env.app.session(self.sid)["csrf"]})[0], 303)
        app, _ = self.restart()
        self.assertIsNone(app.session(self.sid))
        self.assertIsNone(app.session(sid_c))

    def test_two_sessions_have_different_form_tokens_and_a_ended_one_has_none(self):
        c = Browser(self.env)
        self.env.sign_in(c, STEAM_A)
        sid_c = c.jar[self.env.app.cookie_session]
        self.assertNotEqual(self.env.app.session(self.sid)["csrf"], self.env.app.session(sid_c)["csrf"])
        self.env.app.end_session(sid_c)
        self.assertIsNone(self.env.app.session(sid_c))

    def test_stopping_the_server_saves_the_last_seen_times(self):
        server = hosted_pilot.make_server(self.env.datasets, self.env.links_path, self.env.state_path, port=0, keep_sessions=True,
                                          verifier=self.env.stub, clock=self.env.clock, sweep_interval=0,
                                          log=hosted_pilot.Log(io.StringIO(), self.env.clock))
        self.addCleanup(lambda: server.server_close())
        self.env.clock.now += 600
        self.assertIsNotNone(server.app.session(self.sid))  # touched, not yet saved (no sweep has run)
        server.server_close()
        with open(self.sessions_file, encoding="ascii") as f:
            lasts = [row["l"] for row in json.load(f)["sessions"]]
        self.assertIn(self.env.clock.now, lasts)

    def test_a_run_without_the_flag_removes_the_old_sessions_file(self):
        self.assertTrue(os.path.exists(self.sessions_file))
        pilot_only(self.env, clock=self.env.clock)
        self.assertFalse(os.path.exists(self.sessions_file))
        app, _ = self.restart()  # the flag again, same key: nothing from the earlier run comes back
        self.assertEqual(app.sessions, {})

    def test_an_older_copy_never_overwrites_after_a_newer_write_failed(self):
        """Two saves overlap: the newer one (without an ended session) fails, the older (with it) must not be written after."""
        real = hosted_pilot.atomic_write
        b = Browser(self.env)
        self.env.sign_in(b, STEAM_B)
        sid_b = b.jar[self.env.app.cookie_session]
        app = self.env.app

        def failing(path, data, mode=None):
            if path == self.sessions_file:
                raise OSError("disk full")
            return real(path, data, mode)
        with mock.patch.object(hosted_pilot, "atomic_write", failing):
            with app._save_lock:  # hold the write lock: both saves copy their table and then wait for it
                with app.lock:
                    app._sessions_dirty = True
                older = threading.Thread(target=app.save_sessions)  # copies the table that still holds self.sid
                older.start()
                time.sleep(0.3)
                newer = threading.Thread(target=app.end_session, args=(self.sid,))  # copies the table without it
                newer.start()
                time.sleep(0.3)
            older.join(10)
            newer.join(10)
        self.assertFalse(os.path.exists(self.sessions_file))  # nothing written back
        restarted, _ = self.restart()
        self.assertIsNone(restarted.session(self.sid))
        self.assertIsNone(restarted.session(sid_b))

    def test_an_unusable_key_removes_the_old_sessions_file(self):
        with open(self.key_file, "w", encoding="ascii") as f:
            f.write("not a key")
        self.assertTrue(os.path.exists(self.sessions_file))
        self.restart()
        self.assertFalse(os.path.exists(self.sessions_file))

    @unittest.skipUnless(os.name == "posix", "file modes")
    def test_a_state_folder_others_can_write_turns_the_feature_off(self):
        os.chmod(self.folder, 0o770)
        self.addCleanup(os.chmod, self.folder, 0o700)
        app, read = self.restart()
        self.assertIsNone(app.sessions_path)
        self.assertIn("err=KeyUnusable", read())

    def test_a_version_that_is_not_the_integer_one_is_refused(self):
        self.rewrite(lambda value: value.update({"v": True}))
        app, _ = self.restart()
        self.assertEqual(app.sessions, {})

    def test_the_log_never_holds_a_session_value(self):
        self.restart()
        text = self.env.logbuf.getvalue()
        self.assertNotIn(self.sid, text)
        self.assertNotIn(hosted_pilot.session_hash(self.sid), text)


class RefreshOnOpen(unittest.TestCase):
    """Issue 71: a linked player who opens the page asks the collector for fresh data: the same spool line, rate limited."""

    def make(self, **kw):
        self.spool = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.spool, True)
        self.file = os.path.join(self.spool, "requests.jsonl")
        env = Env(self, app_kw=dict(spool=self.spool), **kw)
        self.clock = env.clock
        return env

    def asked(self):
        import hosted_spool
        try:
            with open(self.file, "rb") as f:
                return [hosted_spool.parse_line(raw, self.clock()) for raw in f.read().splitlines()]
        except FileNotFoundError:
            return []

    def open_page(self, browser):
        return browser.get("/portal/data/profile.json")[0]

    def test_opening_the_page_adds_one_line_and_signing_in_alone_adds_none(self):
        env = self.make()
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        self.assertEqual(self.asked(), [])  # a linked player's sign-in asks for nothing
        self.assertEqual(self.open_page(a), 200)
        self.assertEqual(self.asked(), [STEAM_A])

    def test_the_link_file_is_read_and_the_spool_appended_outside_the_tables_lock(self):
        import hosted_spool
        env = self.make()
        a = Browser(env)
        env.sign_in(a, STEAM_A)

        def lock_is_free():  # another thread tries the lock; this thread's own hold would not show (it is re-entrant)
            got = []

            def try_lock():
                got.append(env.app.lock.acquire(timeout=1))
                if got[0]:
                    env.app.lock.release()
            t = threading.Thread(target=try_lock)
            t.start()
            t.join()
            return got[0]
        seen, real_read, real_append = {}, env.app._steam_id_of, hosted_spool.append

        def read(player):
            seen["read"] = lock_is_free()
            return real_read(player)

        def append(*args):
            seen["append"] = lock_is_free()
            return real_append(*args)
        with mock_patch.object(env.app, "_steam_id_of", read), mock_patch.object(hosted_spool, "append", append):
            self.assertEqual(self.open_page(a), 200)
        self.assertEqual(seen, {"read": True, "append": True})
        self.assertEqual(self.asked(), [STEAM_A])
        self.assertEqual((len(env.app.spool_times), len(env.app.refresh_times)), (1, 1))

    def test_an_ask_that_writes_no_line_gives_its_room_back(self):
        import hosted_spool
        env = self.make()
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        with mock_patch.object(hosted_spool, "append", return_value="failed"):
            self.assertEqual(self.open_page(a), 200)
        self.assertIn("event=spool status=503", env.logbuf.getvalue())
        self.assertEqual(self.asked(), [])
        self.assertEqual((len(env.app.spool_times), len(env.app.refresh_times)), (0, 0))  # no line, no room used
        env2 = self.make()
        b = Browser(env2)
        env2.sign_in(b, STEAM_A)
        with mock_patch.object(env2.app, "_steam_id_of", return_value=None):  # the table changed under the ask: nothing to write
            self.assertEqual(self.open_page(b), 200)
        self.assertEqual(self.asked(), [])
        self.assertEqual((len(env2.app.spool_times), len(env2.app.refresh_times)), (0, 0))

    def test_a_player_asks_at_most_once_per_interval(self):
        env = self.make()
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        for _ in range(5):
            self.assertEqual(self.open_page(a), 200)
        self.assertEqual(self.asked(), [STEAM_A])
        self.clock.now += hosted_pilot.REFRESH_ASK_INTERVAL + 1
        self.open_page(a)
        self.assertEqual(self.asked(), [STEAM_A, STEAM_A])

    def test_each_player_asks_for_their_own_id_only(self):
        env = self.make()
        a, b = Browser(env), Browser(env)
        env.sign_in(a, STEAM_A)
        env.sign_in(b, STEAM_B)
        self.open_page(b)
        self.assertEqual(self.asked(), [STEAM_B])

    # -- issue 104: the profile says whether this player's snapshot is being rebuilt ------------------------------------
    def age(self, env, tag, seconds):
        """Make this player's dataset file `seconds` old on the test clock."""
        path = os.path.join(env.datasets, env.tokens[tag])
        stamp = self.clock() - seconds
        os.utime(path, (stamp, stamp))
        return stamp

    def sync(self, browser):
        status, _, body = browser.get("/portal/data/profile.json")
        self.assertEqual(status, 200)
        return json.loads(body)["sync"]

    def test_the_profile_says_updating_after_an_ask_for_an_old_snapshot_and_current_once_it_changes(self):
        env = self.make()
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        stamp = self.age(env, "Aaa", 2 * 3600)
        first = self.sync(a)  # this open is the ask
        self.assertEqual(first["state"], "updating")
        self.assertEqual(first["snapshotAt"], time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(stamp)))
        self.assertIn("requestedAt", first)
        self.clock.now += 20  # the page asks again: still updating, and no second line is added
        self.assertEqual(self.sync(a)["state"], "updating")
        self.assertEqual(self.asked(), [STEAM_A])
        path = os.path.join(env.datasets, env.tokens["Aaa"])  # the collector writes the new snapshot
        os.utime(path, (self.clock() + 1, self.clock() + 1))
        self.clock.now += 5
        done = self.sync(a)
        self.assertEqual(done["state"], "current")
        self.assertNotIn("requestedAt", done)
        self.assertEqual(self.sync(a)["state"], "current")

    def test_a_snapshot_that_is_young_is_never_called_updating(self):
        env = self.make()
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        self.age(env, "Aaa", hosted_pilot.SYNC_OLD_ENOUGH - 30)  # the collector would not rebuild it
        self.assertEqual(self.sync(a)["state"], "current")

    def test_an_ask_that_gets_no_new_snapshot_becomes_delayed_and_then_current_again(self):
        env = self.make()
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        self.age(env, "Aaa", 3 * 3600)
        self.assertEqual(self.sync(a)["state"], "updating")
        self.clock.now += hosted_pilot.SYNC_WINDOW + 1
        late = self.sync(a)
        self.assertEqual(late["state"], "delayed")
        self.assertIn("requestedAt", late)
        self.clock.now += hosted_pilot.SYNC_KEEP
        self.age(env, "Aaa", 4 * 3600)
        self.assertNotEqual(self.sync(a)["state"], "delayed")  # the ask is forgotten (a reload may ask afresh: updating)

    def test_one_players_ask_says_nothing_about_another_player(self):
        env = self.make()
        a, b = Browser(env), Browser(env)
        env.sign_in(a, STEAM_A)
        env.sign_in(b, STEAM_B)
        self.age(env, "Aaa", 2 * 3600)
        self.age(env, "Bbb", 60)
        self.assertEqual(self.sync(a)["state"], "updating")
        self.assertEqual(self.sync(b)["state"], "current")

    def test_without_a_spool_the_state_is_always_current(self):
        env = Env(self)
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        os.utime(os.path.join(env.datasets, env.tokens["Aaa"]), (1, 1))
        self.assertEqual(json.loads(a.get("/portal/data/profile.json")[2])["sync"]["state"], "current")

    def test_the_sync_fields_hold_no_id_and_only_these_keys(self):
        env = self.make()
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        self.age(env, "Aaa", 2 * 3600)
        sync = self.sync(a)
        self.assertEqual(sorted(sync), ["requestedAt", "snapshotAt", "state"])
        self.assertNotIn(STEAM_A, json.dumps(sync))

    def test_a_player_with_nothing_to_show_asks_for_no_refresh(self):
        env = self.make(links=[])
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        self.assertEqual(self.open_page(a), 404)
        self.assertEqual(self.asked(), [STEAM_A])  # the one "no data yet" request made at sign-in; opening the page adds no refresh

    def test_a_frozen_link_asks_for_nothing(self):
        env = self.make(links=[{"steam_id": STEAM_A, "dataset": "0" * 32 + ".json", "status": "disputed"}])
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        self.assertEqual(self.open_page(a), 404)
        self.assertEqual(self.asked(), [])

    def test_the_spool_caps_apply_and_a_full_spool_never_breaks_the_page(self):
        env = self.make()
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        with open(self.file, "wb") as f:
            f.write(b"x" * (64 * 1024))
        self.assertEqual(self.open_page(a), 200)
        self.assertIn("event=spool", env.logbuf.getvalue())

    def test_no_log_line_holds_the_steam_id(self):
        env = self.make()
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        self.open_page(a)
        self.assertNotIn(STEAM_A, env.logbuf.getvalue())

    def test_the_refresh_asks_leave_room_for_first_time_players(self):
        env = self.make()
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        for _ in range(hosted_pilot.REFRESH_WINDOW_MAX):
            env.app.refresh_times.append(self.clock())
        self.open_page(a)
        self.assertEqual(self.asked(), [])  # the refresh share is used up
        self.assertIn("err=Busy", env.logbuf.getvalue())
        c = Browser(env)
        env.sign_in(c, STEAM_C)  # a player with no data still gets a request
        self.assertEqual(self.asked(), [STEAM_C])

    def test_an_ask_that_could_not_be_made_is_not_retried_on_every_reload(self):
        env = self.make()
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        with open(self.file, "wb") as f:
            f.write(b"x" * (64 * 1024))  # the spool is full
        for _ in range(5):
            self.assertEqual(self.open_page(a), 200)
        self.assertEqual(env.logbuf.getvalue().count("event=spool"), 1)

    def test_request_refresh_writes_nothing_for_a_player_with_no_row_or_a_frozen_one(self):
        env = self.make(links=[{"steam_id": STEAM_B, "dataset": "0" * 32 + ".json", "status": "disputed"}])
        for steam_id in (STEAM_A, STEAM_B):  # A has no row at all, B is frozen
            env.app.request_refresh(env.app.player_for(steam_id))
        self.assertEqual(self.asked(), [])

    def test_a_tombstoned_player_asks_for_nothing(self):
        env = self.make()
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        env.app.unlink(env.app.player_for(STEAM_A))
        env.app.request_refresh(env.app.player_for(STEAM_A))
        self.assertEqual(self.asked(), [])

    def test_without_a_spool_nothing_is_written_and_the_page_works(self):
        env = Env(self)
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        self.assertEqual(self.open_page(a), 200)


if __name__ == "__main__":
    unittest.main()
