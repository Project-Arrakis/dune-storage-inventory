"""What a player or a visitor reads on every error page the hosted server draws itself (issue 322): one short plain sentence for the status and a visible
link to the home page, never a heading and nothing else. A signed-in player's "too many requests" is the visitor's page without the sign-in button.

Everything goes through the real HTTP layer on a loopback port (the rig of test_hosted_pilot.py). Steam's answer is a stub; nothing here reaches the internet.
"""
import html, os, re, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import hosted_pilot  # noqa: E402
from test_hosted_pilot import Browser, Env, STEAM_A, stall, wait_until  # noqa: E402

HOME = re.compile(r'<a href="/">Imperium home</a>')
MAIN = re.compile(r"<main class=\"card\"><h1>(.*?)</h1>(.*?)</main>", re.S)
SIGN_IN_BUTTON = '<a class="btn" href="/login">Sign in with Steam</a>'


def parts(body):
    """(heading, the page's body text without tags, the main's html) of an error page."""
    m = MAIN.search(body.decode("utf-8"))
    assert m, body
    return html.unescape(m.group(1)), html.unescape(re.sub(r"<[^>]+>", " ", m.group(2))).split(), m.group(2)


class ErrorPages(unittest.TestCase):
    def assert_says_and_links_home(self, status, body, want_sentence):
        heading, words, main = parts(body)
        self.assertTrue(heading, status)
        sentence = re.search(r'<p class="lead">([^<]+)</p>', main)
        self.assertIsNotNone(sentence, (status, main))  # a sentence under the heading, not an empty page
        self.assertEqual(sentence.group(1), want_sentence, status)
        self.assertLessEqual(len(sentence.group(1).split()), 14, status)  # short
        self.assertRegex(main, HOME, status)  # a visible link in the page itself, not only the mark in the header
        self.assertNotIn("<script", main)

    def test_each_status_the_server_draws_has_one_plain_sentence_and_a_home_link(self):
        env = Env(self)
        visitor = Browser(env)
        said = hosted_pilot.ERROR_SENTENCES
        status, _, body = visitor.get("/nothing")
        self.assertEqual(status, 404)
        self.assert_says_and_links_home(404, body, "There is nothing at this address.")
        status, _, body = visitor.request("PUT", "/")[:3]
        self.assertEqual(status, 405)
        self.assert_says_and_links_home(405, body, "This address does not take that kind of request.")
        status, _, body = visitor.get("/", host="evil.example")
        self.assertEqual(status, 421)
        self.assert_says_and_links_home(421, body, "This address is not served here.")
        signed = Browser(env)
        env.sign_in(signed, STEAM_A)
        status, _, body = signed.post("/unlink", {})  # the box is not ticked
        self.assertEqual(status, 400)
        self.assert_says_and_links_home(400, body, "That request could not be used. Go back and try again.")
        status, _, body = signed.post("/logout", csrf="not-the-token")
        self.assertEqual(status, 403)
        self.assert_says_and_links_home(403, body, "That was not allowed. Open the page again, then try once more.")
        for code in (400, 403, 404, 405, 408, 421, 429, 500, 503):
            self.assertIn(code, said)
        self.assertEqual(hosted_pilot.error_body(414), '<p class="lead">%s</p>%s' % (hosted_pilot.ERROR_FALLBACK, hosted_pilot.HOME_LINK))  # a status with no sentence of its own

    def test_a_visitors_429_has_the_sentence_the_sign_in_button_and_the_home_link(self):
        env = Env(self, limits=dict(hosted_pilot.DEFAULT_LIMITS, anon=(2, 0.0001)))
        visitor = Browser(env)
        last = [visitor.get("/nothing") for _ in range(5)][-1]
        self.assertEqual(last[0], 429)
        self.assertTrue(int(last[1]["retry-after"]) >= 1)
        self.assert_says_and_links_home(429, last[2], "Too many requests right now. Wait a minute, then reload.")
        self.assertIn(SIGN_IN_BUTTON, last[2].decode())

    def test_a_signed_in_players_429_is_the_visitors_page_without_the_sign_in_button(self):
        env = Env(self, limits=dict(hosted_pilot.DEFAULT_LIMITS, anon=(2, 0.0001), read=(2, 0.0001), player=(1000, 100.0)))
        visitor = Browser(env)
        theirs = [visitor.get("/nothing") for _ in range(5)][-1]
        signed = Browser(env)
        env.sign_in(signed, STEAM_A)
        mine = None
        for _ in range(8):
            got = signed.get("/nothing")
            if got[0] == 429:
                mine = got
                break
        self.assertIsNotNone(mine, "the signed-in player never reached the limit")
        self.assertTrue(int(mine[1]["retry-after"]) >= 1)
        self.assert_says_and_links_home(429, mine[2], "Too many requests right now. Wait a minute, then reload.")
        self.assertNotIn("/login", mine[2].decode())  # signed in already
        self.assertNotIn("Sign in", parts(mine[2])[2])
        # the same page: the only difference is the button
        self.assertEqual(mine[2].decode().replace("<p>" + SIGN_IN_BUTTON + "</p>", ""), theirs[2].decode().replace("<p>" + SIGN_IN_BUTTON + "</p>", ""))

    def test_the_busy_503_says_so_and_links_home(self):
        env = Env(self, app_kw=dict(forwarded_header="X-Real", per_client=2))
        held = [stall(self, env, "198.51.100.1") for _ in range(2)]
        self.assertTrue(wait_until(lambda: sum(env.server.in_flight.values()) == 2))
        status, headers, body = Browser(env).request("GET", "/", headers=[("X-Real", "198.51.100.1")])[:3]
        self.assertEqual((status, headers["retry-after"]), (503, "1"))
        self.assert_says_and_links_home(503, body, "The site is busy right now. Wait a moment, then try again.")
        self.assertEqual(parts(body)[0], "Busy, try again")
        for s in held:
            s.close()
        self.assertTrue(wait_until(lambda: env.server.in_flight == {}))

    def test_the_sign_in_that_did_not_work_keeps_its_button_and_gains_a_home_link(self):
        env = Env(self)
        status, _, body = Browser(env).get("/auth/callback?state=nothing")
        self.assertEqual(status, 400)
        self.assertIn(SIGN_IN_BUTTON, body.decode())
        self.assertRegex(body.decode(), HOME)


if __name__ == "__main__":
    unittest.main()
