"""Phase C pilot server (tools/hosted_pilot.py): everything goes through the real HTTP layer on a loopback port.

Steam's answer is a stub; nothing here reaches the internet. Every marker is built from parts so no public-safety scan reads it as real.
"""
import ipaddress
from unittest import mock
from unittest.mock import patch as mock_patch
import contextlib, hashlib, http.client, io, json, os, re, secrets, shutil, socket, ssl, struct, subprocess, sys, tempfile, threading, time, unittest
from urllib.parse import parse_qsl, urlencode, urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import build_hosted, hosted_pilot  # noqa: E402
from test_build_hosted import feed, markers  # noqa: E402

STEAM_A, STEAM_B, STEAM_C = ("7656" + "1198000000001", "7656" + "1198000000002", "7656" + "1198000000003")
SIGNED = "signed,op_endpoint,claimed_id,identity,return_to,response_nonce,assoc_handle"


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
        limits = limits or dict(hosted_pilot.DEFAULT_LIMITS, login=(1000, 100.0), callback=(1000, 100.0), post=(1000, 100.0))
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
        for path in ("/portal/data/d1.json", "/portal/data/profile.json", "/portal/js/main.js", "/portal/css/portal.css"):
            self.assertEqual(nobody.get(path)[0], 404, path)
        status, headers, _ = nobody.get("/portal/")
        self.assertEqual((status, headers["location"]), (303, "/"))

    def test_the_signed_in_player_gets_the_page_files(self):
        status, headers, body = self.a.get("/portal/")
        self.assertEqual(status, 200)
        self.assertIn(b"<html", body.lower())
        self.assertEqual(self.a.get("/portal/js/main.js")[0], 200)
        self.assertEqual(self.a.get("/portal/js/nosuchfile.js")[0], 404)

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
        self.a.jar[self.env.app.cookie_state] = secrets.token_hex(16)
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
            "not a steam id": {"openid.claimed_id": "https://steamcommunity.com/openid/id/12345678901234567"},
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
            self.assertEqual(json.load(f), {"revoked": [token]})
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
        roomy = dict(hosted_pilot.DEFAULT_LIMITS, login=(10**6, 1e3), callback=(10**6, 1e3), post=(10**6, 1e3), read=(10**6, 1e3), all=(10**6, 1e3))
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
        # a later push of either file is deleted on the next request and never served
        data = build_hosted.hosted_dataset(feed("Aab", 3), {}, 3, "S3")
        with open(paths["Aab"], "w", encoding="utf-8") as f:
            json.dump(data, f)
        again = Browser(self.env)
        self.env.sign_in(again, STEAM_A)
        self.assertEqual(again.get("/portal/data/d1.json")[0], 404)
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
        self.assertFalse(os.path.exists(stuck))  # the next request's sweep removed it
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
        return dict(hosted_pilot.DEFAULT_LIMITS, login=(10**6, 1e3), callback=(10**6, 1e3), post=(10**6, 1e3), read=(10**6, 1e3), all=(10**6, 1e3))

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


class Surface(unittest.TestCase):
    def check_headers(self, headers, secure, form=False):
        for name in ("cache-control", "x-content-type-options", "referrer-policy", "cross-origin-resource-policy",
                     "cross-origin-opener-policy", "x-frame-options", "permissions-policy", "content-security-policy"):
            self.assertIn(name, headers)
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertEqual(headers["referrer-policy"], "no-referrer")
        self.assertEqual(headers["cross-origin-resource-policy"], "same-origin")
        self.assertEqual(headers["x-frame-options"], "DENY")
        csp = headers["content-security-policy"]
        for part in ("default-src 'none'", "script-src 'self'", "base-uri 'none'", "frame-ancestors 'none'",
                     "form-action 'self'" if form else "form-action 'none'"):
            self.assertIn(part, csp)
        self.assertNotIn("unsafe", csp)
        self.assertFalse([h for h in headers if h.startswith("access-control-")])
        self.assertEqual("strict-transport-security" in headers, secure)

    def test_the_pages_are_styled_named_imperium_and_stay_strict(self):
        env = Env(self)
        out = Browser(env)
        status, headers, body = out.get("/")
        text = body.decode()
        self.assertEqual(status, 200)
        self.assertIn("<h1>Imperium</h1>", text)
        self.assertNotIn("Player Portal pilot", text)
        self.assertIn("Sign in with Steam", text)
        self.assertIn('href="/assets/imperium.css"', text)
        # the stylesheet is the one file a signed-out visitor may read, and it is served as css with the strict headers
        status, headers, css = out.get("/assets/imperium.css")
        self.assertEqual(status, 200)
        self.assertTrue(headers["content-type"].startswith("text/css"))
        self.assertIn(b"--spice", css)
        self.check_headers(headers, False)
        # ... and nothing else of the portal is: every other file still answers 404 without a session
        for path in ("/portal/css/portal.css", "/portal/js/main.js", "/portal/index.html", "/assets/other.css", "/assets/imperium.css/x",
                     "/assets/imperium.css/", "/assets/IMPERIUM.css", "/assets/%2e%2e/portal/index.html", "/assets/../portal/index.html",
                     "/assets/imperium.css;x"):
            self.assertEqual(out.get(path)[0], 404, path)
        # signed in: the same shell, no inline style, no script, no handler, no outside address except the site's own links
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        for page_text in (text, a.get("/")[2].decode(), out.get("/auth/callback")[2].decode()):
            self.assertNotRegex(page_text, r"(?i)<script|<style|\sstyle=|\son[a-z]+=|javascript:")
            for url in re.findall(r'(?:href|src|action)="(https?://[^"]+)"', page_text):
                self.assertTrue(url.startswith("https://mentat-link.darkdante.org/"), url)
        signed_in = a.get("/")[2].decode()
        self.assertEqual(signed_in.count('name="csrf"'), 3)  # sign out, sign out everywhere, unlink
        self.assertEqual(signed_in.count('name="confirm"'), 1)
        self.assertIn('<button type="submit" class="danger">Unlink and delete my data</button>', signed_in)
        self.assertIn('<button type="submit" class="quiet">Sign out everywhere</button>', signed_in)
        self.assertEqual(a.get("/")[1]["content-security-policy"].count("form-action 'self'"), 1)  # forms only where signed in
        self.assertIn("form-action 'none'", out.get("/")[1]["content-security-policy"])
        # the notice does not promise more than unlink does: the operator's link record stays until the operator removes it
        self.assertNotIn("Everything linked to you", signed_in)
        self.assertIn("link record", signed_in)

    def test_the_signed_in_portal_page_says_imperium_and_nothing_local(self):
        env = Env(self)
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        status, headers, body = a.get("/portal/")
        text = body.decode()
        self.assertEqual(status, 200)
        self.assertIn("<title>Imperium</title>", text)
        self.assertIn("Imperium<small>", text)
        for gone in ("Smuggler", "Player Portal", "fetch_servers", "this computer", "#sample"):
            self.assertNotIn(gone, text)
        # a changed page is never guessed at: if an expected line is missing, the page is not served
        path = os.path.join(env.app.portal_dir, "index.html")
        original = open(path, "rb").read()
        try:
            with mock.patch.object(hosted_pilot, "BRAND", ((b"<this text is not in the page>", b"x"),)):
                self.assertEqual(a.get("/portal/")[0], 500)
        finally:
            self.assertEqual(open(path, "rb").read(), original)

    def run_surface(self, https):
        env = Env(self, https=https)
        a = Browser(env)
        env.sign_in(a, STEAM_A)
        results = [("/", False), ("/login", False), ("/auth/callback", False), ("/portal/", False), ("/portal/js/main.js", False),
                   ("/portal/data/d1.json", False), ("/portal/data/profile.json", False), ("/nothing", False), ("/portal/data/x", False),
                   ("/assets/imperium.css", False)]
        for path, form in results:
            for who in (a, Browser(env)):
                status, headers, _ = who.get(path)
                self.check_headers(headers, https, form=(path == "/" and who is a))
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
        env = Env(self, limits=dict(hosted_pilot.DEFAULT_LIMITS, login=(2, 0.01), read=(5, 0.01), post=(2, 0.01)))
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

    def test_the_client_key_is_a_keyed_hash_that_changes_every_day(self):
        env = Env(self)
        lim = env.app.limiter
        today = lim.who("203.0.113.9")
        self.assertNotIn("203.0.113", today)
        self.assertEqual(today, lim.who("203.0.113.9"))
        env.clock.now += 86400
        self.assertNotEqual(today, lim.who("203.0.113.9"))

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

    def test_a_client_over_its_own_limit_does_not_spend_the_shared_one(self):
        env = Env(self, limits=dict(hosted_pilot.DEFAULT_LIMITS, login=(1, 0.0001), **{"all": (10, 0.0001)}))
        b = Browser(env)
        for _ in range(8):
            b.get("/login")
        self.assertGreaterEqual(env.app.limiter.buckets[("all", "*")][0], 7)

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

        def failing(target, data):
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
        return {who for (name, who) in lim.buckets if name == "read"}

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
        self.assertNotIn(("read", lim.who("192.0.2.7")), lim.buckets)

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

    def test_a_connection_reset_mid_request_leaves_one_fixed_shape_line_and_nothing_on_standard_error(self):
        env = Env(self)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.reset(env, b"GET /portal/data/d1.json HTTP/1.1\r\nHost: " + env.host.encode())  # cut inside the headers
            self.assertTrue(self.wait_for(env, "event=conn"), env.logbuf.getvalue())
            self.reset(env, b"POST /logout HTTP/1.0\r\nHost: " + env.host.encode() + b"\r\nContent-Length: 500\r\n"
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

    def test_a_forwarded_header_takes_the_last_line_and_last_value_over_a_real_socket(self):
        env = Env(self)
        browser = Browser(env)
        browser.get("/")  # not named yet: the header is ignored
        lim = env.app.limiter
        self.assertIn(("read", lim.who("127.0.0.1")), lim.buckets)
        env.app.forwarded_header = "X-Real"
        lim.buckets.clear()
        status, _, _, _ = browser.request("GET", "/", headers=[("X-Real", "198.51.100.1"), ("X-Real", "198.51.100.2, 198.51.100.3")])
        self.assertEqual(status, 200)
        seen = {who for (name, who) in lim.buckets if name == "read"}
        self.assertEqual(seen, {lim.who("198.51.100.3")})  # the last line's last value: the one the proxy itself added
        # the same name given by a client in front of the proxy is not believed over the proxy's own
        lim.buckets.clear()
        browser.request("GET", "/", headers=[("X-Real", "203.0.113.5"), ("X-Real", "198.51.100.9")])
        self.assertEqual({who for (name, who) in lim.buckets if name == "read"}, {lim.who("198.51.100.9")})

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

    def test_a_revoked_file_that_comes_back_is_deleted_on_the_next_request_and_never_served(self):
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
        self.assertEqual(again.get("/")[0], 200)  # any request: the pilot looks at its revoked list
        self.assertFalse(os.path.exists(path))
        env.sign_in(again, STEAM_A)
        self.assertEqual(again.get("/portal/data/d1.json")[0], 404)
        self.assertTrue(os.path.exists(os.path.join(env.datasets, env.tokens["Bbb"])))  # only the revoked one

    def test_the_server_will_not_start_without_its_revoked_list_unless_told_to_make_one(self):
        env = Env(self)
        missing = os.path.join(env.work, "elsewhere", "revoked.json")
        with self.assertRaises(ValueError) as caught:
            hosted_pilot.make_server(env.datasets, env.links_path, missing, port=0)
        self.assertIn("--init-state", str(caught.exception))
        self.assertFalse(os.path.exists(missing))
        server = hosted_pilot.make_server(env.datasets, env.links_path, missing, port=0, init_state=True)
        server.server_close()
        with open(missing, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"revoked": []})
        hosted_pilot.make_server(env.datasets, env.links_path, missing, port=0).server_close()  # now it starts without the flag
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


if __name__ == "__main__":
    unittest.main()
