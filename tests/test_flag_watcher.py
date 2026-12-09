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
                            (event("sweep", 500, "OSError"), "sweep"),
                            (event("vendored", 500, "TableRefused"), "refused"),
                            (event("sessions", 500, "KeyUnusable"), "session key"),
                            (event("sessions", 500, "NotSaved"), "session store"),
                            (event("sessions", 500, "StaleKept"), "session store"),
                            (event("sessions", 500, "Unreadable"), "saved sessions"),
                            (event("spool", 503, "Full"), "spool is full"),
                            (event("spool", 503, "Failed"), "spool"),
                            (event("spool", 500, "Failed"), "spool"),
                            (event("unlink", 500, "LinkRowsKept"), "--purge-deleted-rows"),
                            (event("portal", 500, "PageChanged"), "default page"),
                            (event("static", 500, "PageChanged"), "default page")):
            text = flag_watcher.message_for(line)
            self.assertIsNotNone(text, line)
            self.assertIn(words, text)

    def test_everyday_events_and_noise_are_ignored(self):
        for line in (event("home", 200), event("portal", 200), event("login", 302), event("busy", 503, "Busy"), event("tls", 400, "Handshake"),
                     event("deadline", 408, "Deadline"), event("sessions", 500, "KeyChanged"), event("spool", 429, "Busy"),
                     event("unlink", 500, "LinkChanged"), event("links-note", 200, "Deleted"), event("unlink", 500, "DeleteFailed"), "",
                     "random text", "Dec 02 python3[1]: something", event("links", 500, "Other")):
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
        row = {"steam_id": "7656" + "1190000000001", "dataset": "a" * 32 + ".json", "status": "disputed"}
        links = hosted_pilot.Links([row, dict(row, steam_id="7656" + "1190000000002"), {"junk": 1}], b"k")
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

    def test_every_error_class_the_portal_logs_for_these_events_is_either_posted_or_known_to_be_quiet(self):
        """The table must not drift from the portal: read the portal's source for each (event, status, error) it can log."""
        source = open(os.path.join(ROOT, "tools", "hosted_pilot.py"), encoding="utf-8").read()
        found = set(re.findall(r'emit\("(sessions|spool|vendored|unlink)", (\d+), "00000000", err="([A-Za-z]+)"', source))
        found |= {("sessions", "500", e) for e in re.findall(r'err="StaleKept" if stale else "(NotSaved)"', source)}
        found |= {("spool", "503", e) for e in ("Full", "Failed")}
        quiet = {("sessions", "500", "KeyChanged"), ("spool", "429", "Busy"), ("unlink", "500", "LinkChanged"), ("unlink", "500", "DeleteFailed")}
        self.assertTrue(found)
        for key in found:
            if key not in quiet:
                self.assertIn(key, flag_watcher.FIXED, key)

    def test_the_collectors_log_shape_is_its_own_and_what_it_writes_is_understood(self):
        import hosted_collector
        sink = io.StringIO()
        log = hosted_collector.Log(sink, clock=lambda: 0)
        log.emit("run-stopped", err="ConsoleFailed")
        log.emit("run", built=1, waiting=0)
        log.emit("stopped", err="KeyRefused")
        lines = sink.getvalue().splitlines()
        for line in lines:
            self.assertIsNotNone(flag_watcher.COLLECTOR_EVENT.fullmatch(line), line)
        self.assertIsNone(flag_watcher.message_for(lines[0]))
        self.assertIsNone(flag_watcher.message_for(lines[1]))
        self.assertIn("key", flag_watcher.message_for(lines[2]))
        self.assertIsNone(flag_watcher.message_for("1970-01-01T00:00:00Z collector event=stopped err=Other"))

    def test_a_collector_that_cannot_start_is_said_without_its_text(self):
        text = flag_watcher.message_for("collector: the configuration file cannot be read as JSON")
        self.assertIn("could not start", text)
        self.assertNotIn("JSON", text)
        for line in ("collector:", "xcollector: abc", "collector: " + "x" * 400, "collector: bad\x00"):
            self.assertIsNone(flag_watcher.message_for(line), line)

    def says(self, key, line, *words):
        """The line gets exactly the collector text `key` (issue 366), which holds each of `words`."""
        text = flag_watcher.message_for(collector_line(*line[:1], **line[1]))
        self.assertEqual(text, flag_watcher.COLLECTOR_TEXTS[key], line)
        for word in words:
            self.assertIn(word, text)

    def test_a_spool_file_the_collector_cannot_read_has_its_own_text(self):
        self.says("spool-unreadable", ("spool", {"err": "Unreadable"}), "cannot read", "tries again")

    def test_a_spool_file_the_collector_set_aside_has_its_own_text(self):
        self.says("spool-set-aside", ("spool", {"err": "Unreadable", "why": "SetAside"}), "set it aside", "not taken in")

    def test_a_spool_rename_that_failed_has_its_own_text(self):
        self.says("spool-rename-failed", ("spool", {"err": "RenameFailed"}), "cannot move", "write access")

    def test_a_spool_remove_that_failed_has_its_own_text(self):
        self.says("spool-remove-failed", ("spool", {"err": "RemoveFailed"}), "cannot remove")

    def test_a_pass_with_a_spool_failure_has_its_own_text(self):
        self.says("spool-failed", ("run-stopped", {"err": "SpoolFailed"}), "request spool", "saved queue")

    def test_a_player_set_aside_for_time_has_its_own_text(self):
        self.says("player-set-aside", ("unbuildable", {"err": "TimeUp"}), "set a player aside", "does not fit")

    def test_an_incomplete_player_list_has_its_own_text(self):
        self.says("players-unavailable", ("run-stopped", {"err": "PlayersUnavailable"}), "player list", "stopped early")

    def test_a_reset_state_file_has_its_own_text(self):
        self.says("state-reset", ("state-reset", {"err": "Unreadable"}), "saved queue", "starts empty")

    def test_the_new_collector_texts_are_fixed_distinct_and_hold_no_id_name_or_path(self):
        keys = ("spool-unreadable", "spool-set-aside", "spool-rename-failed", "spool-remove-failed", "spool-failed", "player-set-aside",
                "players-unavailable", "state-reset")
        texts = [flag_watcher.COLLECTOR_TEXTS[k] for k in keys]
        self.assertEqual(len(set(texts)), len(keys))
        self.assertEqual(set(flag_watcher.COLLECTOR_FIXED.values()) | {"state-reset"}, set(keys))
        for text in texts:
            self.assertNotRegex(text, r"[0-9]{3}|[/\\]|=|event|err")  # no number, path, field or log word is carried
            self.assertLess(len(text), 260)

    def test_the_same_event_with_another_word_is_not_said(self):
        """Only the words the collector writes get a text: a line that merely looks like one is ignored."""
        for name, fields in (("spool", {"err": "StateNotSaved"}), ("spool", {"err": "StateNotSaved", "why": "Released"}),
                             ("spool", {"err": "Other"}), ("spool", {"err": "RenameFailed", "why": "SetAside"}),
                             ("unbuildable", {"err": "Unusable"}), ("unbuildable", {"err": "Unexpected"}),
                             ("run-stopped", {"err": "ConsoleFailed"}), ("run-stopped", {"err": "StateNotSaved"}), ("spool", {}),
                             ("refresh-skipped", {"why": "SetAside"})):
            self.assertIsNone(flag_watcher.message_for(collector_line(name, **fields)), (name, fields))

    def test_the_collectors_real_log_lines_for_these_events_have_the_shape_the_watcher_reads(self):
        import hosted_collector
        sink = io.StringIO()
        log = hosted_collector.Log(sink, clock=lambda: 0)
        log.emit("spool", err="Unreadable", why="SetAside")
        log.emit("unbuildable", err="TimeUp")
        log.emit("run-stopped", err="PlayersUnavailable")
        log.emit("state-reset", err="Unreadable")
        lines = sink.getvalue().splitlines()
        self.assertEqual([flag_watcher.message_for(line) for line in lines],
                         [flag_watcher.COLLECTOR_TEXTS[k] for k in ("spool-set-aside", "player-set-aside", "players-unavailable", "state-reset")])

    def test_every_spool_word_the_collector_logs_is_said_or_known_to_be_covered_by_the_pass_text(self):
        """The table must not drift from the collector: read its source for each word it gives spool_event and each event it emits whole."""
        source = open(os.path.join(ROOT, "tools", "hosted_collector.py"), encoding="utf-8").read()
        words = set(re.findall(r'spool_event\("([A-Za-z]+)"', source))
        self.assertTrue({"Unreadable", "RenameFailed", "RemoveFailed", "StateNotSaved"} <= words, words)
        for word in words - {"StateNotSaved"}:  # a queue that cannot be saved says itself through run-stopped err=SpoolFailed
            self.assertIn(("spool", word), {k[:2] for k in flag_watcher.COLLECTOR_FIXED}, word)
        self.assertIn('emit("run-stopped", err="SpoolFailed")', source)
        self.assertIn('emit("unbuildable", err="TimeUp")', source)
        self.assertIn('emit("state-reset", err="Unreadable")', source)
        self.assertIn('raise Transient("PlayersUnavailable")', source)

    def test_the_backups_kept_line_is_exactly_its_shape(self):
        self.assertTrue(flag_watcher.BACKUP_KEPT.fullmatch("imperium-backup: kept 20261207T032015Z"))
        self.assertFalse(flag_watcher.BACKUP_KEPT.fullmatch("imperium-backup: kept 20261207T032015Z and more"))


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


def collector_line(name, **fields):
    return " ".join(["%s collector event=%s" % (STAMP, name)] + ["%s=%s" % kv for kv in fields.items()])


class Watching(unittest.TestCase):
    """The counts and timers the watcher keeps: repeated events, collector passes, silence."""

    def watcher(self, **kw):
        self.sent, self.clock, self.err = [], Clock(), io.StringIO()

        def send(text):
            self.sent.append(text)
            return None
        return flag_watcher.Watcher(send, self.clock, self.err, **kw)

    def test_one_busy_line_is_normal_and_three_in_five_minutes_are_said(self):
        w = self.watcher()
        w.handle(event("busy", 503, "Busy"))
        self.clock.now += 10
        w.handle(event("busy", 503, "Busy"))
        self.assertEqual(self.sent, [])
        self.clock.now += 10
        w.handle(event("busy", 503, "Busy"))
        self.assertEqual(len(self.sent), 1)
        self.assertIn("turning connections away", self.sent[0])

    def test_busy_lines_spread_over_an_hour_are_never_said(self):
        w = self.watcher()
        for _ in range(30):
            self.clock.now += 200
            w.handle(event("busy", 503, "Busy"))
        self.assertEqual(self.sent, [])

    def test_deadline_lines_need_ten_in_five_minutes(self):
        w = self.watcher()
        for _ in range(9):
            w.handle(event("deadline", 408, "Deadline"))
            self.clock.now += 5
        self.assertEqual(self.sent, [])
        w.handle(event("deadline", 408, "Headers"))
        self.assertEqual(len(self.sent), 1)
        self.assertIn("cut off", self.sent[0])

    def test_the_busy_message_is_not_repeated_within_the_hour(self):
        w = self.watcher()
        for _ in range(20):
            self.clock.now += 10
            w.handle(event("busy", 503, "Busy"))
        self.assertEqual(len(self.sent), 1)

    def test_key_refused_is_said_at_once(self):
        w = self.watcher()
        w.handle(collector_line("stopped", err="KeyRefused"))
        self.assertEqual(len(self.sent), 1)
        self.assertIn("refused the collector's key", self.sent[0])

    def test_three_passes_in_a_row_that_stopped_early_are_said_and_a_clean_pass_starts_again(self):
        w = self.watcher()

        def failing():
            w.handle(collector_line("run-stopped", err="ConsoleFailed"))
            w.handle(collector_line("run", built=0, waiting=2))
        failing()
        failing()
        w.handle(collector_line("run", built=1, waiting=0))  # a clean pass
        failing()
        failing()
        self.assertEqual(self.sent, [])
        failing()
        self.assertEqual(len(self.sent), 1)
        self.assertIn("stopped early", self.sent[0])

    def cut_pass(self, w, err="TimeUp", **counts):
        """One collector pass as the log shows it: the cut line, then the pass's one `run` line."""
        w.handle(collector_line("run-cut", err=err))
        fields = dict(kept=0, refused=0, built=0, dropped=0, waiting=5, refreshed=0, adopted=0, listed=0)
        fields.update(counts)
        w.handle(collector_line("run", **fields))

    def test_passes_that_are_cut_with_nothing_built_or_refreshed_and_players_waiting_are_said_after_a_few_in_a_row(self):
        self.assertTrue(2 <= flag_watcher.CUT_PASSES_IN_A_ROW <= 6)  # "a few": more would leave a stalled collector unsaid for hours
        w = self.watcher(collector_silence=90 * 60)
        for n in range(flag_watcher.CUT_PASSES_IN_A_ROW - 1):
            self.clock.now += 60
            self.cut_pass(w, err="SlowDown" if n % 2 else "TimeUp")
        self.assertEqual(self.sent, [])
        self.clock.now += 60
        self.cut_pass(w)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("cut short", self.sent[0])
        self.assertEqual(self.sent[0], flag_watcher.COLLECTOR_TEXTS["cut-passes"])
        self.assertNotRegex(self.sent[0], r"[/\\@]|https?|[0-9]{5}")
        # and every such pass is a sign of life for the silence timer, so the silent text is not what says it
        self.clock.now += 80 * 60
        w.check_silence()
        self.assertEqual(len(self.sent), 1)

    def test_a_cut_pass_that_got_work_done_or_left_nobody_waiting_or_a_whole_pass_starts_the_count_again(self):
        for good in (lambda w: self.cut_pass(w, built=1), lambda w: self.cut_pass(w, refreshed=2), lambda w: self.cut_pass(w, waiting=0),
                     lambda w: self.cut_pass(w, listed=2),  # the pass got further in the player list: a long list being read, not a stall
                     lambda w: w.handle(collector_line("run", kept=0, built=0, waiting=5, refreshed=0))):  # the last one was not cut at all
            w = self.watcher()
            for _ in range(flag_watcher.CUT_PASSES_IN_A_ROW - 1):
                self.cut_pass(w)
            good(w)
            for _ in range(flag_watcher.CUT_PASSES_IN_A_ROW - 1):
                self.cut_pass(w)
            self.assertEqual(self.sent, [])

    def test_a_cut_line_alone_is_not_a_pass_and_the_wait_is_not_a_cut_pass(self):
        w = self.watcher()
        for _ in range(10):
            w.handle(collector_line("run-cut", err="TimeUp"))  # no `run` line follows: the pass is not over
        self.assertEqual(self.sent, [])
        for _ in range(10):  # a plain pass with players waiting (a console that is slow to answer is not a cut)
            w.handle(collector_line("run", built=0, waiting=5, refreshed=0))
        self.assertEqual(self.sent, [])

    def test_the_cut_text_is_said_once_an_hour_at_most(self):
        w = self.watcher()
        for _ in range(flag_watcher.CUT_PASSES_IN_A_ROW + 6):
            self.clock.now += 60
            self.cut_pass(w)
        self.assertEqual(len(self.sent), 1)

    def test_a_500_that_has_no_text_of_its_own_is_said_when_five_come_within_five_minutes(self):
        w = self.watcher()
        for _ in range(4):
            w.handle(event("data", 500, "ValueError"))
            self.clock.now += 20
        self.assertEqual(self.sent, [])
        w.handle(event("request", 500, "KeyError"))  # another route, another class: still one count
        self.assertEqual(len(self.sent), 1)
        self.assertIn("keeps answering 500", self.sent[0])

    def test_500s_spread_over_an_hour_are_never_said(self):
        w = self.watcher()
        for _ in range(30):
            self.clock.now += 100
            w.handle(event("request", 500, "OSError"))
        self.assertEqual(self.sent, [])

    def test_a_500_with_a_fixed_text_is_said_at_once_and_does_not_count_towards_the_repeated_rule(self):
        w = self.watcher()
        w.handle(event("portal", 500, "PageChanged"))
        self.assertEqual(len(self.sent), 1)
        self.assertIn("default page", self.sent[0])
        for _ in range(4):
            w.handle(event("static", 500, "PageChanged"))  # the same text: not again within the hour, and no repeated-500 text either
        self.assertEqual(len(self.sent), 1)

    def test_the_500s_the_portal_writes_in_its_normal_work_are_not_counted(self):
        w = self.watcher()
        for _ in range(10):
            for line in (event("sessions", 500, "KeyChanged"), event("unlink", 500, "LinkChanged"), event("unlink", 500, "DeleteFailed")):
                w.handle(line)
        self.assertEqual(self.sent, [])
        self.assertEqual(len(w.any_500), 0)

    def test_the_count_of_500s_keeps_only_the_last_few(self):
        w = self.watcher()
        for _ in range(100):
            w.handle(event("data", 500, "ValueError"))
        self.assertEqual(len(w.any_500), flag_watcher.ANY_500[1])

    def test_systemds_start_limit_lines_for_the_portal_are_said_with_the_hooks_text_and_no_other_unit_is(self):
        for line in ("imperium.service: Start request repeated too quickly.", "imperium.service: Failed with result 'start-limit-hit'.",
                     "  imperium.service: Failed with result 'start-limit-hit'.  "):
            self.assertEqual(flag_watcher.message_for(line), flag_watcher.NOTIFY["portal"], line)
        for line in ("imperium-collector.service: Failed with result 'start-limit-hit'.", "other-imperium.service: Start request repeated too quickly.",
                     "imperium.service: Start request repeated too quickly", "imperium.service: Failed with result 'exit-code'.",
                     "imperium.service: Start request repeated too quickly. now see this url: https://example.test"):
            self.assertIsNone(flag_watcher.message_for(line), line)
        w = self.watcher()
        w.handle("imperium.service: Start request repeated too quickly.")
        w.handle("imperium.service: Failed with result 'start-limit-hit'.")  # the same text: said once
        self.assertEqual(self.sent, [flag_watcher.NOTIFY["portal"]])

    def test_three_automatic_restarts_within_an_hour_are_said_and_slower_ones_are_not(self):
        w = self.watcher()
        for n in (1, 2):
            w.handle("imperium.service: Scheduled restart job, restart counter is at %d." % n)
            self.clock.now += 600
        self.assertEqual(self.sent, [])
        w.handle("imperium.service: Scheduled restart job, restart counter is at 3.")
        self.assertEqual(len(self.sent), 1)
        self.assertIn("restarted by itself", self.sent[0])
        self.assertNotRegex(self.sent[0], r"[/\\@]|https?|[0-9]{5}")
        w = self.watcher()
        for n in range(1, 30):
            self.clock.now += 3000  # a restart every 50 minutes: two at most in any hour
            w.handle("imperium.service: Scheduled restart job, restart counter is at %d." % n)
        self.assertEqual(self.sent, [])
        w.handle("imperium-collector.service: Scheduled restart job, restart counter is at 9.")  # another unit's line is not ours
        self.assertEqual(self.sent, [])

    def test_other_statuses_do_not_count_as_500s(self):
        w = self.watcher()
        for _ in range(20):
            w.handle(event("request", 503, "Busy"))
            w.handle(event("request", 404))
            w.handle(event("data", 200))
        self.assertEqual(self.sent, [])

    def test_two_run_stopped_lines_in_one_pass_count_as_one_pass(self):
        w = self.watcher()
        for _ in range(2):
            w.handle(collector_line("run-stopped", err="ConsoleFailed"))
            w.handle(collector_line("run-stopped", err="StateNotSaved"))
            w.handle(collector_line("run", built=0, waiting=0))
        self.assertEqual(self.sent, [])

    def test_a_silent_collector_is_said_after_the_limit_and_a_pass_resets_it(self):
        w = self.watcher(collector_silence=90 * 60)
        self.clock.now += 90 * 60 - 1
        w.check_silence()
        self.assertEqual(self.sent, [])
        w.handle(collector_line("run", built=0, waiting=0))
        self.clock.now += 90 * 60 - 1
        w.check_silence()
        self.assertEqual(self.sent, [])
        self.clock.now += 2
        w.check_silence()
        self.assertEqual(len(self.sent), 1)
        self.assertIn("no pass", self.sent[0])
        self.clock.now += 600
        w.check_silence()  # still silent: not said again within the hour
        self.assertEqual(len(self.sent), 1)
        self.clock.now += 3600
        w.check_silence()
        self.assertEqual(len(self.sent), 2)

    def test_a_silent_backup_is_said_and_a_kept_line_resets_it(self):
        w = self.watcher(backup_silence=36 * 3600)
        self.clock.now += 35 * 3600
        w.handle("imperium-backup: kept 20261207T032015Z")
        self.clock.now += 35 * 3600
        w.check_silence()
        self.assertEqual(self.sent, [])
        self.clock.now += 3600 + 1
        w.check_silence()
        self.assertEqual(len(self.sent), 1)
        self.assertIn("backup", self.sent[0])

    def test_nothing_is_watched_for_silence_unless_asked(self):
        w = self.watcher()
        self.clock.now += 10 * 86400
        w.check_silence()
        self.assertEqual(self.sent, [])

    def test_the_run_loop_checks_the_timers_while_lines_keep_coming(self):
        sent = []

        def lines():
            for _ in range(30):
                yield event("home", 200) + "\n"
                time.sleep(0.02)
        w = flag_watcher.Watcher(lambda t: sent.append(t) or None, time.time, io.StringIO(), collector_silence=0.1)
        flag_watcher.run(lines(), w, tick=0.1)
        self.assertTrue(any("no pass" in t for t in sent))


    def test_each_new_collector_text_is_said_at_once_and_not_again_within_the_hour(self):
        lines = (collector_line("spool", err="Unreadable"), collector_line("spool", err="Unreadable", why="SetAside"),
                 collector_line("spool", err="RenameFailed"), collector_line("spool", err="RemoveFailed"),
                 collector_line("run-stopped", err="SpoolFailed"), collector_line("unbuildable", err="TimeUp"),
                 collector_line("run-stopped", err="PlayersUnavailable"), collector_line("state-reset", err="Unreadable"))
        w = self.watcher()
        for line in lines:
            w.handle(line)
        self.assertEqual(len(self.sent), len(lines))
        self.assertEqual(len(set(self.sent)), len(lines))
        for _ in range(3):
            self.clock.now += 600
            for line in lines:
                w.handle(line)
        self.assertEqual(len(self.sent), len(lines))  # the hour is not over yet
        self.clock.now += 3600
        w.handle(lines[0])
        self.assertEqual(self.sent[len(lines):], [self.sent[0]])  # and then it is said again

    def test_a_spool_failure_still_counts_as_a_pass_that_stopped_early(self):
        w = self.watcher()
        for _ in range(flag_watcher.PASSES_IN_A_ROW):
            w.handle(collector_line("run-stopped", err="SpoolFailed"))
            w.handle(collector_line("run", built=0, waiting=2))
        self.assertEqual(self.sent, [flag_watcher.COLLECTOR_TEXTS["spool-failed"], flag_watcher.COLLECTOR_TEXTS["passes-failing"]])


class Hook(unittest.TestCase):
    """--notify NAME: the failure hook of the portal's, the collector's and the backup's units."""

    def test_each_hook_posts_its_own_fixed_text_once_and_exits_zero(self):
        for name in ("portal", "collector", "backup"):
            sent = []
            self.assertEqual(flag_watcher.notify(name, lambda t: sent.append(t) or None, sleep=lambda s: None), 0)
            self.assertEqual(sent, [flag_watcher.NOTIFY[name]])

    def test_a_failed_post_is_tried_three_times_then_exits_one(self):
        sent, slept = [], []
        self.assertEqual(flag_watcher.notify("backup", lambda t: sent.append(t) or "Http500", sleep=slept.append), 1)
        self.assertEqual((len(sent), len(slept)), (3, 2))

    def test_a_second_try_that_works_exits_zero(self):
        results = ["OSError", None]
        self.assertEqual(flag_watcher.notify("collector", lambda t: results.pop(0), sleep=lambda s: None), 0)

    def test_only_the_three_known_names_are_accepted_and_the_texts_hold_nothing_but_words(self):
        self.assertEqual(sorted(flag_watcher.NOTIFY), ["backup", "collector", "portal"])
        self.assertEqual(len(set(flag_watcher.NOTIFY.values())), 3)  # three different texts
        for text in flag_watcher.NOTIFY.values():
            self.assertNotRegex(text, r"[/\\@]|https?|[0-9]{5}")

    def test_main_refuses_an_unknown_name_and_posts_for_a_known_one(self):
        path = os.path.join(tempfile.mkdtemp(), "hook")
        self.addCleanup(shutil.rmtree, os.path.dirname(path), True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(GOOD_URL)
        if os.name == "posix":
            os.chmod(path, 0o600)
        with self.assertRaises(SystemExit) as caught, mock.patch("sys.stderr", io.StringIO()):
            flag_watcher.main(["--webhook-file", path, "--notify", "nginx"])
        self.assertEqual(caught.exception.code, 2)
        sent = []
        with mock.patch.object(flag_watcher, "post", lambda url, text: sent.append(text) or None):
            self.assertEqual(flag_watcher.main(["--webhook-file", path, "--notify", "collector"]), 0)
        self.assertEqual(sent, [flag_watcher.NOTIFY["collector"]])
        sent.clear()
        with mock.patch.object(flag_watcher, "post", lambda url, text: sent.append(text) or None):
            self.assertEqual(flag_watcher.main(["--webhook-file", path, "--notify", "portal"]), 0)
        self.assertEqual(sent, [flag_watcher.NOTIFY["portal"]])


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

    def settings(self, text):
        found = {}
        for raw in text.replace("\\\n", " ").splitlines():
            if "=" in raw and not raw.lstrip().startswith("#"):
                name, _, value = raw.partition("=")
                found.setdefault(name.strip(), []).append(value.strip())
        return found

    def collector_unit(self):
        with open(os.path.join(ROOT, "deploy", "hosted-collector", "imperium-collector.service"), encoding="utf-8") as f:
            return f.read()

    def test_the_collector_and_the_backup_both_have_a_failure_hook_that_names_the_alert_unit(self):
        self.assertEqual(self.settings(self.collector_unit()).get("OnFailure"), ["imperium-alert-collector.service"])
        self.assertEqual(self.settings(self.read("imperium-backup.service")).get("OnFailure"), ["imperium-alert-backup.service"])

    def test_the_hooks_are_in_the_unit_section_where_systemd_reads_them(self):
        for text in (self.collector_unit(), self.read("imperium-backup.service")):
            self.assertLess(text.index("OnFailure="), text.index("[Service]"))

    def test_the_collector_has_no_start_limit_given_its_five_minute_wait(self):
        collector = self.settings(self.collector_unit())
        self.assertEqual(collector.get("StartLimitIntervalSec"), ["0"])
        self.assertNotIn("StartLimitBurst", collector)
        self.assertEqual(collector.get("RestartSec"), ["300"])
        self.assertEqual(collector.get("Restart"), ["on-failure"])

    def test_each_alert_unit_is_a_oneshot_that_posts_its_own_fixed_text_as_the_watchers_user(self):
        for name in ("collector", "backup"):
            text = self.read("imperium-alert-%s.service" % name)
            s = self.settings(text)
            self.assertEqual(s["Type"], ["oneshot"])
            self.assertEqual(s["User"], ["imperium-flags"])
            self.assertNotIn("[Install]", text)  # started by the hooks only
            self.assertIn("ConditionPathExists=/etc/imperium/discord-webhook", text)
            exec_start = " ".join(s["ExecStart"])
            self.assertIn("flag_watcher.py", exec_start)
            self.assertTrue(exec_start.endswith("--notify " + name), exec_start)
            for key, value in (("NoNewPrivileges", "yes"), ("ProtectSystem", "strict"), ("PrivateTmp", "yes"), ("CapabilityBoundingSet", ""),
                               ("RestrictAddressFamilies", "AF_INET AF_INET6 AF_UNIX")):
                self.assertEqual(s.get(key), [value], key)

    def test_every_hook_target_is_a_shipped_unit_and_names_a_text_the_tool_has(self):
        for name, text in (("collector", self.collector_unit()), ("backup", self.read("imperium-backup.service"))):
            target = self.settings(text)["OnFailure"]
            self.assertEqual(target, ["imperium-alert-%s.service" % name])
            self.assertTrue(os.path.exists(os.path.join(ROOT, "deploy", "imperium", target[0])), target)
            self.assertIn(name, flag_watcher.NOTIFY)

    def test_the_watcher_reads_the_three_units_it_needs_and_asks_for_the_silence_checks(self):
        names = [flag_watcher.JOURNAL[i + 1] for i, a in enumerate(flag_watcher.JOURNAL) if a == "-u"]
        self.assertEqual(names, ["imperium", "imperium-collector", "imperium-backup"])
        exec_start = " ".join(self.settings(self.read("imperium-flags.service"))["ExecStart"])
        self.assertIn("--collector-silence-minutes 90", exec_start)
        self.assertIn("--backup-silence-hours 36", exec_start)


class Source(unittest.TestCase):
    def test_lines_from_a_command_arrive_and_the_stream_ends_with_it(self):
        got = list(flag_watcher.lines_from([sys.executable, "-c", "print('a'); print('b')"]))
        self.assertEqual([g.strip() for g in got], ["a", "b"])

    def test_the_module_never_prints_a_url(self):
        text = open(os.path.join(ROOT, "tools", "flag_watcher.py"), encoding="utf-8").read()
        self.assertNotRegex(text, r"print\([^)]*\burl\b")


if __name__ == "__main__":
    unittest.main()
