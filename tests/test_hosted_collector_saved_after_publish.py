"""What the collector built is saved right after it is published, not at the end of the pass (issue 326).

The collector used to record a built dataset in memory and save that record when the pass ended. A stop or a kill in between left files
that were served but unknown to the collector: a player with one character is adopted again, a player with several is not, so their data
was never refreshed and no line said so. Every Steam id is built from parts so that no public-safety scan reads it as real.
"""
import json, os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import hosted_collector  # noqa: E402
from test_hosted_collector import AGE, SID_A, Rig  # noqa: E402


def two_characters(rig):
    """SID_A has a second character (actor 103), so its first build writes two datasets."""
    rig.fake.players.append(("103", "Aaa Alt"))
    rig.fake.platforms["103"] = {"platform_id": SID_A, "platform_name": "Steam"}
    rig.fake.bases.append({"base_id": 9, "name": "BaseAlt", "map": "HaggaBasin", "owner_name": "Aaa Alt", "partition_id": 1,
                           "partitionMap": "Survival_1"})
    rig.fake.rosters[9] = [("103", 1)]


class SavedAfterPublish(unittest.TestCase):
    def new_process(self, rig):
        """A collector as a new process makes one: the old one's lock is released, its queue and refresh list are read from the work folder."""
        if rig.collector.lock_fd is not None:
            os.close(rig.collector.lock_fd)
            rig.collector.lock_fd = None
        collector = hosted_collector.build_collector(rig.args, log=hosted_collector.Log(rig.logbuf), find=lambda: AGE,
                                                     sleep=rig.sleeps.append, clock=lambda: rig.now)
        self.addCleanup(lambda: collector.lock_fd is not None and os.close(collector.lock_fd))
        return collector

    def test_a_kill_right_after_the_publish_leaves_every_character_known_to_the_next_start(self):
        rig = Rig(self, refresh_hours=4)
        two_characters(rig)
        rig.ask(SID_A)
        collector = rig.start()
        real = hosted_collector.Collector.handle

        def handle_then_die(self, *args, **kwargs):
            real(self, *args, **kwargs)
            self.save_state = lambda: None  # from here on nothing is saved: the process was killed at this point, before the end of the pass
            raise KeyboardInterrupt

        hosted_collector.Collector.handle = handle_then_die
        try:
            with self.assertRaises(KeyboardInterrupt):
                collector.run_once()
        finally:
            hosted_collector.Collector.handle = real
        rows = rig.rows()
        self.assertEqual(len(rows), 2, rig.logbuf.getvalue())  # both characters are served ...
        again = self.new_process(rig)
        self.assertEqual(set(again.built), {r["dataset"] for r in rows})  # ... and both are known, with the character each was built from
        self.assertEqual(sorted(b["actor"] for b in again.built.values()), ["101", "103"])

    def test_the_state_file_holds_the_new_datasets_while_the_pass_is_still_running(self):
        rig = Rig(self, refresh_hours=4)
        rig.ask(SID_A)
        collector = rig.start()
        seen = []
        real = hosted_collector.Collector.save_built

        def look(self):
            real(self)
            with open(os.path.join(rig.workdir, hosted_collector.STATE_FILE), encoding="utf-8") as f:
                seen.append(sorted(json.load(f)["built"]))

        hosted_collector.Collector.save_built = look
        try:
            collector.run_once()
        finally:
            hosted_collector.Collector.save_built = real
        self.assertEqual(seen, [sorted(r["dataset"] for r in rig.rows())])

    def test_a_save_that_fails_right_after_the_publish_does_not_end_the_pass(self):
        rig = Rig(self, refresh_hours=4)
        rig.ask(SID_A)
        collector = rig.start()
        real = hosted_collector.Collector.save_state
        calls = []

        def fail_once(self):
            calls.append(1)
            if len(calls) == 2:  # the first save is the spool's, the second the one after the publish
                raise OSError("disk full")
            real(self)

        hosted_collector.Collector.save_state = fail_once
        try:
            counts = collector.run_once()
        finally:
            hosted_collector.Collector.save_state = real
        self.assertEqual(counts["built"], 1, rig.logbuf.getvalue())
        self.assertNotIn("run-stopped", rig.logbuf.getvalue())  # the end of the pass saved it
        self.assertIn("event=state-not-saved why=AfterPublish", rig.logbuf.getvalue())  # and the failed one was said
        self.assertEqual(set(self.new_process(rig).built), {r["dataset"] for r in rig.rows()})

    def test_the_state_is_saved_when_closing_the_reader_is_interrupted(self):
        rig = Rig(self, refresh_hours=4)
        rig.ask(SID_A)
        collector = rig.start()
        order = []
        real_close, real_save = hosted_collector.Reader.close, hosted_collector.Collector.save_state

        def close_interrupted(self):
            order.append("close")
            raise KeyboardInterrupt

        def save(self):
            order.append("save")
            real_save(self)

        hosted_collector.Reader.close, hosted_collector.Collector.save_state = close_interrupted, save
        try:
            with self.assertRaises(KeyboardInterrupt):
                collector.run_once()
        finally:
            hosted_collector.Reader.close, hosted_collector.Collector.save_state = real_close, real_save
        self.assertEqual(order[-2:], ["close", "save"])  # the save ran after the interrupted close

    def test_a_dataset_that_cannot_be_adopted_says_so_in_one_line(self):
        rig = Rig(self, refresh_hours=1)
        rig.ask(SID_A)
        rig.run()
        (row,) = rig.rows()
        rig.collector.built.clear()  # as if built before a state reset
        rig.fake.platforms["102"] = {"platform_id": SID_A, "platform_name": "Steam"}  # two characters: ambiguous
        rig.collector.profiles.clear()
        rig.run()
        lines = [t for t in rig.logbuf.getvalue().splitlines() if "event=adopt-skipped" in t]
        self.assertEqual(len(lines), 1, rig.logbuf.getvalue())
        self.assertTrue(lines[0].endswith("event=adopt-skipped why=SeveralCharacters"), lines[0])
        self.assertNotIn(row["dataset"], rig.logbuf.getvalue())
        for _ in range(2):  # inside the wait: not said again on every pass
            rig.now += rig.collector.list_ttl + 1
            rig.run()
        self.assertEqual(rig.logbuf.getvalue().count("event=adopt-skipped"), 1)

    def test_a_player_with_several_characters_and_several_rows_is_not_adopted_and_the_collector_says_so(self):
        """The issue's own case: a state that is lost with two rows in the link table (two characters) means no adoption, and one line says so."""
        rig = Rig(self, refresh_hours=1)
        two_characters(rig)
        rig.ask(SID_A)
        rig.run()
        self.assertEqual(len(rig.rows()), 2)
        rig.collector.built.clear()  # as if the state had been lost before it was saved
        rig.run()
        lines = [t for t in rig.logbuf.getvalue().splitlines() if "event=adopt-skipped" in t]
        self.assertEqual(len(lines), 1, rig.logbuf.getvalue())
        self.assertTrue(lines[0].endswith("event=adopt-skipped why=SeveralRows"), lines[0])
        self.assertEqual(rig.collector.built, {})
        for _ in range(2):  # inside the wait: not said again on every pass
            rig.now += rig.collector.list_ttl + 1
            rig.run()
        self.assertEqual(rig.logbuf.getvalue().count("event=adopt-skipped"), 1)


if __name__ == "__main__":
    unittest.main()
