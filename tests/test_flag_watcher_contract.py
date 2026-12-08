"""The alert watcher reads the collector's real log (issue 317, the watcher's part).

tests/test_flag_watcher.py feeds the watcher lines that the tests write themselves. If the collector ever renamed a count on its `run` line
(`built`, `refreshed`, `waiting`) the watcher's rule for cut passes would stop firing and every one of those tests would still pass. These tests
run the real collector against the stand-in console and give the watcher the lines it really logs.
"""
import io, os, sys, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import flag_watcher  # noqa: E402
import hosted_collector  # noqa: E402
from test_collector_pass_budget import Clock  # noqa: E402
from test_hosted_collector import AGE, SID_A, SID_B, SID_C, Rig  # noqa: E402


class RealLog(unittest.TestCase):
    def setUp(self):
        self.rig, self.clock = Rig(self), Clock()
        self.sent = []
        self.watcher = flag_watcher.Watcher(lambda text: self.sent.append(text) or None, lambda: 1000.0, io.StringIO())
        self.fed = 0

    def collector(self, **limits):
        for name, value in limits.items():
            setattr(self.rig.args, name, value)
        rig = self.rig
        rig.collector = hosted_collector.build_collector(rig.args, log=hosted_collector.Log(rig.logbuf), find=lambda: AGE, sleep=self.clock.sleep,
                                                         clock=lambda: rig.now, monotonic=self.clock.monotonic)

        def die():
            if rig.collector.lock_fd is not None:
                os.close(rig.collector.lock_fd)
                rig.collector.lock_fd = None
        self.addCleanup(die)
        return rig.collector

    def pass_and_feed(self):
        """One real pass; the watcher is given the lines it logged."""
        self.rig.run()
        lines = self.rig.logbuf.getvalue().splitlines()
        for line in lines[self.fed:]:
            self.watcher.handle(line)
        self.fed = len(lines)
        return lines

    def test_passes_the_collector_really_cuts_with_nothing_built_are_said_after_a_few_in_a_row(self):
        collector = self.collector(pause=20.0, max_seconds=100)  # every read costs 20 seconds: the pass is cut before the first build
        self.rig.ask(SID_A, SID_B, SID_C)
        for n in range(flag_watcher.CUT_PASSES_IN_A_ROW - 1):
            self.pass_and_feed()
            self.assertEqual(self.sent, [], "after pass %d" % (n + 1))
        lines = self.pass_and_feed()
        self.assertTrue(any("event=run-cut" in line for line in lines), lines)
        self.assertEqual(self.sent, [flag_watcher.COLLECTOR_TEXTS["cut-passes"]], "\n".join(lines))
        self.assertEqual(len(collector.queue), 3)  # and the players are still waiting: that is what the text is about

    def test_a_real_pass_that_builds_something_ends_the_run_of_cut_passes(self):
        collector = self.collector(pause=20.0, max_seconds=100)
        self.rig.ask(SID_A, SID_B, SID_C)
        for _ in range(flag_watcher.CUT_PASSES_IN_A_ROW - 1):
            self.pass_and_feed()
        self.assertEqual(self.watcher.cut_passes, flag_watcher.CUT_PASSES_IN_A_ROW - 1)
        collector.max_seconds, collector.pause = 100000, 0.0  # a quieter console: the next pass builds
        lines = self.pass_and_feed()
        self.assertIn("built=2", " ".join(lines))
        self.assertEqual((self.watcher.cut_passes, self.sent), (0, []))

    def test_the_run_line_still_carries_the_counts_the_watcher_reads(self):
        self.collector()
        self.rig.ask(SID_A)
        line = [l for l in self.pass_and_feed() if "event=run " in l][-1]
        for key in ("built", "refreshed", "waiting", "listed"):
            self.assertRegex(line, r" %s=[0-9]+" % key)
        self.assertIsNotNone(flag_watcher.COLLECTOR_EVENT.fullmatch(line))

    def test_passes_that_only_get_further_in_a_long_player_list_are_not_said_to_be_stalled(self):
        """A list that needs more than a few passes is read over several: every one of those passes is cut with nothing built, but each answers
        queries (`listed` on the run line), so the watcher does not count them."""
        rig = self.rig
        rig.fake.players = [("%d" % (3000 + i), c) for i, c in enumerate("abcdefghijklmnopqrstuvwxyz")]
        rig.fake.platforms, rig.fake.search_cap = {}, 3
        with mock.patch.object(hosted_collector, "SEARCH_CAP", 3):
            collector = self.collector(pause=20.0, max_seconds=30)  # two reads a pass: thirteen passes for 27 queries
            rig.ask(SID_A)
            lines = []
            for _ in range(flag_watcher.CUT_PASSES_IN_A_ROW + 2):
                lines = self.pass_and_feed()
        self.assertTrue(any("event=run-cut" in line for line in lines), lines)
        self.assertRegex([l for l in lines if "event=run " in l][-1], r" listed=2( |$)")
        self.assertEqual((self.sent, self.watcher.cut_passes), ([], 0))
        self.assertEqual(len(collector.queue), 1)

    def test_a_walk_that_keeps_being_dropped_for_its_age_is_not_progress(self):
        """A walk that cannot finish within its limit begins again for ever: each pass answers queries, but none of that is progress, so the cut
        passes are said after a few in a row, as for any other stall."""
        rig = self.rig
        rig.fake.players = [("%d" % (3000 + i), c) for i, c in enumerate("abcdefghijklmnopqrstuvwxyz")]
        rig.fake.platforms, rig.fake.search_cap = {}, 3
        with mock.patch.object(hosted_collector, "SEARCH_CAP", 3):
            collector = self.collector(pause=20.0, max_seconds=30)
            rig.ask(SID_A)
            self.pass_and_feed()  # a walk begins: two queries answered, that is progress
            self.assertEqual((self.sent, self.watcher.cut_passes), ([], 0))
            for n in range(flag_watcher.CUT_PASSES_IN_A_ROW):
                self.assertEqual(self.sent, [], "before pass %d" % (n + 2))
                rig.now += collector.partial_ttl + 1  # too old to go on from: it begins again
                lines = self.pass_and_feed()
        self.assertTrue(any("event=listing-restart" in line for line in lines), lines)
        self.assertEqual(self.sent, [flag_watcher.COLLECTOR_TEXTS["cut-passes"]], "\n".join(lines))


if __name__ == "__main__":
    unittest.main()
