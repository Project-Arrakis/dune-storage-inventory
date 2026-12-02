"""tools/flag_watcher.py: what it posts, what it never posts, how often, and how it treats its secret. No network is used."""
import io, os, re, stat, sys, tempfile, unittest, shutil

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import flag_watcher  # noqa: E402

GOOD_URL = "https://discord.com/api/webhooks/" + "1" * 18 + "/" + "a" * 40
STAMP = "2026-12-02T08:00:00Z"


def event(name, status, err="-"):
    return "%s event=%s status=%d rid=0123abcd ref=- err=%s ms=0" % (STAMP, name, status, err)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Messages(unittest.TestCase):
    def test_the_events_the_operator_must_hear_about_become_fixed_text(self):
        for line, words in ((event("links-flag", 200, "Flagged"), "froze or ignored"),
                            (event("orphans-flag", 200, "Flagged"), "no link row"),
                            (event("links", 500, "StateMissing"), "NOBODY"),
                            (event("links", 500, "StateUnreadable"), "NOBODY"),
                            (event("links", 500, "LinksUnreadable"), "NOBODY"),
                            (event("sweep", 500, "OSError"), "sweep")):
            text = flag_watcher.message_for(line)
            self.assertIsNotNone(text, line)
            self.assertIn(words, text)

    def test_everyday_events_and_noise_are_ignored(self):
        for line in (event("home", 200), event("portal", 200), event("login", 302), event("busy", 503, "Busy"), event("tls", 400, "Handshake"),
                     event("deadline", 408, "Deadline"), "", "random text", "Dec 02 python3[1]: something", event("links", 500, "Other")):
            self.assertIsNone(flag_watcher.message_for(line), line)

    def test_a_start_up_flag_line_is_posted_when_it_is_only_counts(self):
        line = "FLAG: 2 datasets claimed by more than one Steam id: frozen for every claimant"
        self.assertEqual(flag_watcher.message_for(line), "portal start-up note: 2 datasets claimed by more than one Steam id: frozen for every claimant")

    def test_a_flag_line_holding_an_id_shaped_number_or_odd_characters_is_never_posted(self):
        for line in ("FLAG: 1 link ignored 7656" + "1198000000001", "FLAG: 1 link <script>", "FLAG: " + "x" * 400, "FLAG: ",
                     "FLAG: 3 links\nFLAG: more", "prefix FLAG: 2 links"):
            self.assertIsNone(flag_watcher.message_for(line), line)

    def test_the_log_line_shape_is_the_servers_own(self):
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import hosted_pilot
        self.assertRegex(event("links-flag", 200, "Flagged"), hosted_pilot.Log.LINE)
        self.assertIsNotNone(flag_watcher.EVENT.fullmatch(event("links-flag", 200, "Flagged")))


class Sending(unittest.TestCase):
    def watcher(self, results=None):
        self.sent, self.clock, self.err = [], Clock(), io.StringIO()
        queue = list(results or [])

        def send(text):
            self.sent.append(text)
            return queue.pop(0) if queue else None
        return flag_watcher.Watcher(send, self.clock, self.err)

    def test_the_same_message_is_sent_once_an_hour(self):
        w = self.watcher()
        line = event("links-flag", 200, "Flagged")
        w.handle(line)
        w.handle(line)
        self.clock.now += 3599
        w.handle(line)
        self.assertEqual(len(self.sent), 1)
        self.clock.now += 2
        w.handle(line)
        self.assertEqual(len(self.sent), 2)

    def test_different_messages_are_each_sent(self):
        w = self.watcher()
        w.handle(event("links-flag", 200, "Flagged"))
        w.handle(event("orphans-flag", 200, "Flagged"))
        self.assertEqual(len(self.sent), 2)

    def test_a_failed_post_is_kept_and_tried_again_with_the_next_line_and_says_only_a_class(self):
        w = self.watcher(["Http500"])
        w.handle(event("links", 500, "StateMissing"))
        self.assertEqual(len(self.sent), 1)
        self.assertIn("Http500", self.err.getvalue())
        self.assertEqual(len(w.pending), 1)
        w.handle(event("noise", 200))
        w.handle(event("orphans-flag", 200, "Flagged"))  # a new message: the old one goes first, then this one
        self.assertEqual(len(w.pending), 0)
        self.assertEqual(len(self.sent), 3)
        self.assertEqual(self.sent[0], self.sent[1])

    def test_the_pending_list_never_grows_without_bound(self):
        w = self.watcher(["Http500"] * 500)
        for n in range(200):
            w.handle("FLAG: %d datasets claimed by more than one Steam id" % n)
        self.assertLessEqual(len(w.pending), flag_watcher.MAX_PENDING)


class Secret(unittest.TestCase):
    def file(self, text, mode=0o600):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        path = os.path.join(d, "hook")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        if os.name == "posix":
            os.chmod(path, mode)
        return path

    def test_only_discord_webhook_addresses_are_accepted(self):
        self.assertTrue(flag_watcher.webhook_ok(GOOD_URL))
        self.assertTrue(flag_watcher.webhook_ok(GOOD_URL.replace("discord.com", "ptb.discord.com")))
        for bad in ("", "http://discord.com/api/webhooks/%s/%s" % ("1" * 18, "a" * 40),
                    "https://discord.com.evil.test/api/webhooks/%s/%s" % ("1" * 18, "a" * 40),
                    "https://evil.test/https://discord.com/api/webhooks/%s/%s" % ("1" * 18, "a" * 40),
                    GOOD_URL + "?x=1", GOOD_URL + "/extra", "https://discord.com/api/webhooks/12/abc", "file:///etc/passwd",
                    "https://127.0.0.1/api/webhooks/%s/%s" % ("1" * 18, "a" * 40), GOOD_URL + "\nhttps://evil.test"):
            self.assertFalse(flag_watcher.webhook_ok(bad), bad)

    def test_the_file_is_read_and_a_bad_one_is_refused_with_a_message_that_holds_no_secret(self):
        self.assertEqual(flag_watcher.read_webhook(self.file(GOOD_URL + "\n")), GOOD_URL)
        with self.assertRaises(ValueError) as caught:
            flag_watcher.read_webhook(self.file("https://evil.test/" + "a" * 30))
        self.assertNotIn("evil", str(caught.exception))
        missing = os.path.join(tempfile.gettempdir(), "no-such-webhook-file")
        with self.assertRaises(ValueError) as caught:
            flag_watcher.read_webhook(missing)
        self.assertNotIn(missing, str(caught.exception))

    @unittest.skipUnless(os.name == "posix", "file modes are a POSIX thing")
    def test_a_file_anyone_can_read_is_refused(self):
        with self.assertRaises(ValueError):
            flag_watcher.read_webhook(self.file(GOOD_URL, 0o644))
        self.assertEqual(flag_watcher.read_webhook(self.file(GOOD_URL, 0o640)), GOOD_URL)

    def test_the_posting_code_names_no_address_in_what_it_returns(self):
        # an unreachable address: the answer is a short class name, never the address
        url = "https://discord.com/api/webhooks/" + "2" * 18 + "/" + "b" * 40
        import urllib.request
        original = urllib.request.urlopen
        urllib.request.urlopen = lambda *a, **k: (_ for _ in ()).throw(OSError("connection to " + url + " refused"))
        try:
            result = flag_watcher.post(url, "test")
        finally:
            urllib.request.urlopen = original
        self.assertEqual(result, "OSError")
        self.assertNotIn("discord", result)


class Source(unittest.TestCase):
    def test_lines_from_a_command_arrive_and_the_stream_ends_with_it(self):
        got = list(flag_watcher.lines_from([sys.executable, "-c", "print('a'); print('b')"]))
        self.assertEqual([g.strip() for g in got], ["a", "b"])

    def test_the_module_never_prints_a_url(self):
        text = open(os.path.join(ROOT, "tools", "flag_watcher.py"), encoding="utf-8").read()
        self.assertNotRegex(text, r"print\([^)]*\burl\b")


if __name__ == "__main__":
    unittest.main()
