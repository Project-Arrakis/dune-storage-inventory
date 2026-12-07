"""tools/flag_watcher.py: what it posts, what it never posts, how often, and how it treats its secret. No network is used."""
import io, os, re, stat, sys, tempfile, threading, time, unittest, shutil
from unittest import mock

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
                            (event("unlink", 500, "LinkRowsKept"), "--purge-deleted-rows"),
                            (event("sweep", 500, "OSError"), "sweep")):
            text = flag_watcher.message_for(line)
            self.assertIsNotNone(text, line)
            self.assertIn(words, text)

    def test_everyday_events_and_noise_are_ignored(self):
        for line in (event("home", 200), event("portal", 200), event("login", 302), event("busy", 503, "Busy"), event("tls", 400, "Handshake"),
                     event("deadline", 408, "Deadline"), event("links-note", 200, "Deleted"), event("unlink", 500, "DeleteFailed"), "", "random text", "Dec 02 python3[1]: something", event("links", 500, "Other")):
            self.assertIsNone(flag_watcher.message_for(line), line)

    def test_each_of_the_portals_four_start_up_flag_texts_is_posted(self):
        for line in ("FLAG: 1 link row ignored: not a Steam id, a dataset file token and a status",
                     "FLAG: 3 link rows ignored: not a Steam id, a dataset file token and a status (2 of them name a usable dataset file: frozen)",
                     "FLAG: 2 datasets claimed by more than one Steam id: frozen for every claimant",
                     "FLAG: 1 link marked disputed: frozen",
                     "FLAG: 1 Steam id linked to more than 20 datasets: the rest are ignored"):
            self.assertEqual(flag_watcher.message_for(line), "portal start-up note: " + line[len("FLAG: "):], line)

    def test_the_removed_deleted_player_flag_is_not_posted_and_a_note_is_not_a_flag(self):
        for line in ("FLAG: 2 link rows belong to a player who deleted their data: refused", "FLAG: 1 link row belongs to a player who deleted their data: refused"):
            self.assertIsNone(flag_watcher.message_for(line), line)

    def test_the_texts_match_what_the_portal_really_writes(self):
        import hosted_pilot
        row = {"steam_id": "7656" + "1198000000001", "dataset": "a" * 32 + ".json", "status": "disputed"}
        links = hosted_pilot.Links([row, dict(row, steam_id="7656" + "1198000000002"), {"junk": 1}], b"k")
        self.assertTrue(links.flags)
        for flag in links.flags:
            self.assertIsNotNone(flag_watcher.message_for("FLAG: " + flag), flag)

    def test_a_flag_line_holding_an_id_shaped_number_or_odd_characters_is_never_posted(self):
        for line in ("FLAG: 1 link ignored 7656" + "1198000000001", "FLAG: 1 link <script>", "FLAG: " + "x" * 400, "FLAG: ",
                     "FLAG: 3 links\nFLAG: more", "prefix FLAG: 2 links", "FLAG: 1 link marked disputed: frozen https://evil.test",
                     "FLAG: 99999999999 datasets claimed by more than one Steam id: frozen for every claimant",
                     "FLAG: 1 link marked disputed: frozen @everyone"):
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

    def test_the_same_line_again_after_a_failed_send_is_tried_again_after_the_wait(self):
        w = self.watcher(["Http500"])
        line = event("links", 500, "StateMissing")
        w.handle(line)
        self.assertEqual(len(self.sent), 1)
        w.handle(line)  # too soon: not tried again yet
        self.assertEqual(len(self.sent), 1)
        self.clock.now += flag_watcher.RETRY_EVERY + 1
        w.handle(line)
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(w.pending, [])

    def test_retry_on_a_timer_sends_a_failed_message_without_any_new_line(self):
        w = self.watcher(["Http500", "Http500"])
        w.handle(event("links", 500, "StateMissing"))
        w.retry()
        self.assertEqual(len(self.sent), 1)  # too soon
        self.clock.now += flag_watcher.RETRY_EVERY + 1
        w.retry()
        self.assertEqual(len(self.sent), 2)  # failed again
        self.clock.now += flag_watcher.RETRY_EVERY + 1
        w.retry()
        self.assertEqual(len(self.sent), 3)
        self.assertEqual(w.pending, [])

    def test_the_run_loop_retries_while_the_log_is_quiet(self):
        results = ["Http500"]
        sent = []

        def send(text):
            sent.append(text)
            return results.pop(0) if results else None

        def lines():
            yield event("links", 500, "StateMissing") + "\n"
            time.sleep(0.6)  # a quiet log
        with mock.patch.object(flag_watcher, "RETRY_EVERY", 0.1):
            w = flag_watcher.Watcher(send, time.time, io.StringIO())
            flag_watcher.run(lines(), w, tick=0.05)
        self.assertEqual(len(sent), 2)
        self.assertEqual(w.pending, [])

    def test_the_pending_list_never_grows_without_bound(self):
        w = self.watcher(["Http500"] * 500)
        for n in range(200):
            w.handle("FLAG: %d datasets claimed by more than one Steam id: frozen for every claimant" % n)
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

    @unittest.skipUnless(os.name == "posix", "file modes are a POSIX thing")
    def test_a_group_readable_file_needs_the_tools_own_group(self):
        path = self.file(GOOD_URL, 0o640)
        real = os.stat(path)
        other = mock.Mock(st_mode=real.st_mode, st_gid=os.getegid() + 1)
        with mock.patch.object(flag_watcher.os, "stat", return_value=other):
            with self.assertRaises(ValueError):
                flag_watcher.read_webhook(path)
        own = mock.Mock(st_mode=real.st_mode, st_gid=os.getegid())
        with mock.patch.object(flag_watcher.os, "stat", return_value=own):
            self.assertEqual(flag_watcher.read_webhook(path), GOOD_URL)

    def test_the_posting_code_makes_one_direct_https_post_to_the_checked_host_and_returns_only_a_class(self):
        url = "https://discord.com/api/webhooks/" + "2" * 18 + "/" + "b" * 40
        seen = {}

        class Conn:
            status = 204

            def __init__(self, host, **kw):
                seen["host"] = host

            def request(self, method, path, body, headers):
                seen.update(method=method, path=path, body=body)

            def getresponse(self):
                return mock.Mock(status=Conn.status)

            def close(self):
                seen["closed"] = True
        with mock.patch.object(flag_watcher.http.client, "HTTPSConnection", Conn):
            self.assertIsNone(flag_watcher.post(url, "test"))
            self.assertEqual((seen["host"], seen["method"], seen["path"]), ("discord.com", "POST", "/api/webhooks/" + "2" * 18 + "/" + "b" * 40))
            self.assertIn(b'"parse": []', seen["body"])  # no mention can ping anyone
            Conn.status = 404
            self.assertEqual(flag_watcher.post(url, "test"), "Http404")
            Conn.status = 302  # a redirect is an answer, never followed
            self.assertEqual(flag_watcher.post(url, "test"), "Http302")
        self.assertTrue(seen["closed"])
        self.assertEqual(flag_watcher.post("https://evil.test/x", "test"), "BadAddress")

    def test_a_network_failure_returns_a_class_name_and_never_the_address(self):
        url = "https://discord.com/api/webhooks/" + "2" * 18 + "/" + "b" * 40

        class Broken:
            def __init__(self, *a, **k):
                pass

            def request(self, *a, **k):
                raise OSError("connection to " + url + " refused")

            def close(self):
                pass
        with mock.patch.object(flag_watcher.http.client, "HTTPSConnection", Broken):
            result = flag_watcher.post(url, "test")
        self.assertEqual(result, "OSError")
        self.assertNotIn("discord", result)


class Units(unittest.TestCase):
    """The shipped unit files do what the docs say: the watcher can be enabled and starts before the portal; the backup folder is
    made at boot; the backup has no network."""

    def read(self, name):
        with open(os.path.join(ROOT, "deploy", "imperium", name), encoding="utf-8") as f:
            return f.read()

    def test_the_watcher_unit_can_be_enabled_and_starts_before_the_portal(self):
        text = self.read("imperium-flags.service")
        self.assertIn("[Install]", text)
        self.assertIn("WantedBy=multi-user.target", text)
        self.assertIn("Before=imperium.service", text)
        self.assertIn("ConditionPathExists=/etc/imperium/discord-webhook", text)

    def test_the_backup_folder_is_made_by_tmpfiles_and_the_job_has_no_network(self):
        self.assertIn("d /var/backups/imperium 0700 root root", self.read("imperium-tmpfiles.conf"))
        self.assertIn("PrivateNetwork=yes", self.read("imperium-backup.service"))
        self.assertIn("WantedBy=timers.target", self.read("imperium-backup.timer"))


class Source(unittest.TestCase):
    def test_lines_from_a_command_arrive_and_the_stream_ends_with_it(self):
        got = list(flag_watcher.lines_from([sys.executable, "-c", "print('a'); print('b')"]))
        self.assertEqual([g.strip() for g in got], ["a", "b"])

    def test_the_module_never_prints_a_url(self):
        text = open(os.path.join(ROOT, "tools", "flag_watcher.py"), encoding="utf-8").read()
        self.assertNotRegex(text, r"print\([^)]*\burl\b")


if __name__ == "__main__":
    unittest.main()
