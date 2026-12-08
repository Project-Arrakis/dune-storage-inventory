"""A pass has a wall-clock budget, and "slow down" waits are capped per pass (issue 242).

A pass used to be limited by read counts only. Each read may wait up to a minute on the socket, and a "slow down" answer was retried 20 times
with waits of up to two minutes each, so a console that answered slowly turned a short build into many minutes and a pass into much longer,
and refresh asks passed their maximum age and were dropped. These tests run the real collector against the stand-in console with a clock of
their own: the collector's pause between reads and its waits after a "slow down" answer move that clock (no test waits for real), so a read
costs `pause` seconds of it. Every Steam id is built from parts so that no public-safety scan reads it as real.
"""
import contextlib, io, os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import hosted_collector  # noqa: E402
from test_hosted_collector import AGE, SID_A, SID_B, SID_C, Rig  # noqa: E402


class Clock:
    """The pass's wall clock: it moves only when the collector pauses or waits."""

    def __init__(self):
        self.now, self.waits = 1000.0, []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.waits.append(seconds)
        self.now += seconds


def queued(collector):
    return [q["s"] for q in collector.queue]


class PassBudget(unittest.TestCase):
    def launch(self, rig, clock, **limits):
        for name, value in limits.items():
            setattr(rig.args, name, value)
        rig.collector = hosted_collector.build_collector(rig.args, log=hosted_collector.Log(rig.logbuf), find=lambda: AGE, sleep=clock.sleep,
                                                         clock=lambda: rig.now, monotonic=clock.monotonic)
        self.addCleanup(self.die, rig.collector)
        return rig.collector

    @staticmethod
    def die(collector):
        """The process ends: the system releases its lock."""
        if collector.lock_fd is not None:
            os.close(collector.lock_fd)
            collector.lock_fd = None

    def test_a_pass_that_has_used_its_time_starts_no_read_keeps_its_queue_and_sets_nobody_aside(self):
        rig, clock = Rig(self), Clock()
        collector = self.launch(rig, clock, pause=20.0, max_seconds=100)  # every read after the first costs 20 seconds: about five reads
        rig.ask(SID_A, SID_B, SID_C)
        counts = rig.run()
        log = rig.logbuf.getvalue()
        self.assertIn("event=run-stopped err=TimeUp", log)
        self.assertEqual((counts["built"], counts["dropped"], counts["waiting"]), (0, 0, 3), log)
        self.assertLessEqual(len(rig.fake.requests), 6)  # the budget is checked before each read: one more is never started
        self.assertEqual(sorted(queued(collector)), sorted([SID_A, SID_B, SID_C]))
        self.assertEqual(collector.negative, {})  # nobody is set aside for the console's slowness
        self.assertEqual(collector.blips, {})
        self.assertEqual(collector.fail_streak, 0)  # the next pass comes at the normal interval
        for word in ("unbuildable", "event=dropped", "Unexpected", "TooLarge"):
            self.assertNotIn(word, log)
        collector.max_seconds, collector.pause = 100000, 0.0  # a quieter console: the same collector, with the time its work needs
        self.assertEqual(rig.run()["built"], 2, rig.logbuf.getvalue())  # the next pass carries on from where this one was cut
        self.assertEqual(sorted(r["steam_id"] for r in rig.rows()), sorted([SID_A, SID_B]))

    def test_the_state_is_saved_with_the_queue_when_the_pass_is_cut(self):
        rig, clock = Rig(self), Clock()
        self.launch(rig, clock, pause=20.0, max_seconds=100)
        rig.ask(SID_A, SID_B)
        rig.run()
        self.assertEqual(sorted(queued(rig.collector)), sorted([SID_A, SID_B]))
        self.die(rig.collector)
        fresh = self.launch(rig, clock)  # a restart reads the saved queue
        self.assertEqual(sorted(queued(fresh)), sorted([SID_A, SID_B]))

    def test_the_waits_after_slow_down_answers_are_capped_in_total_for_the_pass(self):
        rig, clock = Rig(self), Clock()
        collector = self.launch(rig, clock, pause=0.0, max_seconds=100000, max_slow_seconds=180)
        rig.fake.override["/api/players/search"] = (429, {}, [("retry-after", "100")])
        rig.ask(SID_A)
        rig.run()
        log = rig.logbuf.getvalue()
        self.assertIn("event=run-stopped err=SlowDown", log)
        self.assertEqual(clock.waits, [100])  # the second wait of a hundred would have passed 180 in all: it is not made
        self.assertEqual(queued(collector), [SID_A])
        self.assertEqual(collector.blips, {})  # a console that is slow to every player is no player's failure
        self.assertEqual(collector.negative, {})
        self.assertEqual(collector.fail_streak, 0)
        self.assertNotIn("unbuildable", log)

    def test_a_wait_that_would_end_after_the_pass_does_is_not_made_at_all(self):
        rig, clock = Rig(self), Clock()
        collector = self.launch(rig, clock, pause=0.0, max_seconds=60, max_slow_seconds=180)
        rig.fake.override["/api/players/search"] = (429, {}, [("retry-after", "100")])
        rig.ask(SID_A)
        rig.run()
        self.assertIn("event=run-stopped err=TimeUp", rig.logbuf.getvalue())
        self.assertEqual(clock.waits, [])
        self.assertEqual(queued(collector), [SID_A])

    def test_short_waits_still_work_and_the_pass_goes_on(self):
        rig, clock = Rig(self), Clock()
        self.launch(rig, clock, pause=0.0)
        rig.fake.limit_once = True  # one "slow down" with a wait of three seconds
        rig.ask(SID_A)
        self.assertEqual(rig.run()["built"], 1, rig.logbuf.getvalue())
        self.assertIn(3, clock.waits)

    def test_first_time_players_are_answered_before_refresh_asks_of_players_who_have_data(self):
        rig, clock = Rig(self, refresh_hours=4), Clock()
        collector = self.launch(rig, clock, pause=0.0)
        rig.ask(SID_A)
        self.assertEqual(rig.run()["built"], 1)
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 60  # the first player opens the page again, and then a new player signs in
        del rig.fake.requests[:]
        rig.ask(SID_A)
        rig.ask(SID_B)
        rig.run()
        routes = [path for _, path in rig.fake.requests]
        first = lambda needle: next(i for i, path in enumerate(routes) if needle in path)
        self.assertLess(first("/api/players/102/vitals"), first("/api/players/101/vitals"))  # the new player's build came first
        self.assertEqual(sorted(r["steam_id"] for r in rig.rows()), sorted([SID_A, SID_B]))
        self.assertEqual(queued(collector), [])

    def test_the_work_that_uses_up_two_passes_in_a_row_goes_behind_the_others(self):
        rig, clock = Rig(self), Clock()
        collector = self.launch(rig, clock, pause=20.0, max_seconds=60)
        rig.ask(SID_A, SID_B)
        rig.run()
        self.assertEqual(queued(collector), [SID_A, SID_B])  # cut in the first one's answer: it keeps its place the first time
        rig.run()
        self.assertEqual(queued(collector), [SID_B, SID_A])  # and the second time in a row it goes to the back
        self.assertEqual(sorted(queued(collector)), sorted([SID_A, SID_B]))  # nobody was dropped

    def test_a_dataset_whose_refresh_is_cut_by_the_clock_is_kept_and_not_forgotten(self):
        rig, clock = Rig(self, refresh_hours=4), Clock()
        collector = self.launch(rig, clock, pause=0.0)
        rig.ask(SID_A)
        self.assertEqual(rig.run()["built"], 1)
        (row,) = rig.rows()
        collector.pause, collector.max_seconds = 20.0, 50
        rig.now += hosted_collector.LIST_TTL + hosted_collector.OPEN_REFRESH_MIN + 60  # the listing is old and the dataset is due
        rig.ask(SID_A)
        rig.run()
        log = rig.logbuf.getvalue()
        self.assertIn("event=run-stopped err=TimeUp", log)
        self.assertIn(row["dataset"], collector.built)  # still on the refresh list
        self.assertTrue(os.path.isfile(os.path.join(rig.datasets, row["dataset"])))
        self.assertEqual(rig.rows(), [row])
        for word in ("Unexpected", "Forgotten", "event=dropped"):
            self.assertNotIn(word, log)

    def test_a_refresh_cut_while_listing_logs_one_skip_line_with_the_word_of_the_cause(self):
        for retry, word in (("100", "SlowDown"), ("1000", "TimeUp")):  # the console's wait is over the pass's wait cap, or over its time
            with self.subTest(word):
                rig, clock = Rig(self, refresh_hours=4), Clock()
                collector = self.launch(rig, clock, pause=0.0)
                rig.ask(SID_A)
                self.assertEqual(rig.run()["built"], 1)
                (row,) = rig.rows()
                collector.max_seconds = 500 if word == "SlowDown" else 50
                rig.now += hosted_collector.LIST_TTL + hosted_collector.OPEN_REFRESH_MIN + 60  # the listing is read again
                rig.fake.override["/api/players/search"] = (429, {}, [("retry-after", retry)])
                rig.ask(SID_A)
                rig.run()
                lines = [t for t in rig.logbuf.getvalue().splitlines() if "event=refresh-skipped" in t]
                self.assertEqual(len(lines), 1, rig.logbuf.getvalue())
                self.assertTrue(lines[0].endswith("why=%s" % word), lines[0])
                self.assertRegex(lines[0], hosted_collector.Log.LINE.pattern)
                self.assertIn("event=run-stopped err=%s" % word, rig.logbuf.getvalue())
                self.assertIn(row["dataset"], collector.built)

    def test_the_command_line_takes_the_two_limits_and_refuses_nonsense(self):
        rig = Rig(self)
        rig.args.max_seconds, rig.args.max_slow_seconds = 77, 33
        rig.start()
        self.assertEqual((rig.collector.max_seconds, rig.collector.slow_seconds), (77, 33))
        for flag in ("--max-seconds", "--max-slow-seconds"):
            with self.subTest(flag), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                hosted_collector.main(["--config", "x", "--key-file", "x", "--identity", "x", "--datasets", "x", "--links", "x", "--state", "x",
                                       "--spool", "x", "--workdir", "x", flag, "0"])
        self.assertEqual((hosted_collector.PASS_SECONDS, hosted_collector.SLOW_DOWN_SECONDS), (300, 180))


if __name__ == "__main__":
    unittest.main()
