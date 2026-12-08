"""The alert watcher reads the collector's real log (issue 317, the watcher's part).

tests/test_flag_watcher.py feeds the watcher lines that the tests write themselves. If the collector ever renamed a count on its `run` line
(`built`, `refreshed`, `waiting`) the watcher's rule for cut passes would stop firing and every one of those tests would still pass. These tests
run the real collector against the stand-in console and give the watcher the lines it really logs.
"""
import io, os, sys, unittest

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
        for key in ("built", "refreshed", "waiting"):
            self.assertRegex(line, r" %s=[0-9]+" % key)
        self.assertIsNotNone(flag_watcher.COLLECTOR_EVENT.fullmatch(line))


if __name__ == "__main__":
    unittest.main()
