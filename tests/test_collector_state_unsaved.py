"""A state file that cannot be saved for long does not stall the intake of new spool asks (issue 310, found in the review of issue 241).

When the collector's queue cannot be saved (the work folder is full or not writable) it keeps the spool's work file, so that no ask is lost,
and it did not take the portal's spool file in while the work file was there: new asks waited in the portal's file until it was full, and every
pass read the same work file again, so an ask that had been answered came back as a new one. Now a kept work file is read only past what is
already in the queue in memory, and after SPOOL_KEEP_PASSES passes in a row it is let go so that the next ask is taken in. These tests run the
real collector against the stand-in console and the real spool folder. Every Steam id is built from parts so that no public-safety scan
reads it as real.
"""
import os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import hosted_collector, hosted_spool  # noqa: E402
from test_hosted_collector import AGE, SID_A, SID_B, SID_C, Rig  # noqa: E402


class StateCannotBeSaved(unittest.TestCase):
    def broken(self, rig):
        """The state file cannot be written: a folder is in its place."""
        path = os.path.join(rig.workdir, hosted_collector.STATE_FILE)
        os.mkdir(path)
        return path

    def test_an_ask_that_was_answered_is_not_queued_again_by_the_next_pass(self):
        rig = Rig(self, refresh_hours=4)
        self.broken(rig)
        rig.ask(SID_A)
        first = rig.run()
        self.assertEqual((first["kept"], first["built"]), (1, 1), rig.logbuf.getvalue())
        self.assertTrue(os.path.lexists(os.path.join(rig.spool, hosted_spool.WORK)))  # kept: the queue was not saved
        again = rig.run()  # the work file is still there, and its ask has a row now: it would come back as a refresh ask
        self.assertEqual((again["kept"], again["built"], again["refreshed"]), (0, 0, 0), rig.logbuf.getvalue())
        self.assertEqual(len(rig.rows()), 1)

    def test_new_asks_are_taken_in_after_the_set_number_of_passes_in_a_row(self):
        rig = Rig(self, refresh_hours=4)
        self.broken(rig)
        rig.ask(SID_A)
        self.assertEqual(rig.run()["built"], 1)
        rig.ask(SID_B)  # lands in the portal's file, which the collector cannot take in while the work file is kept
        for _ in range(hosted_collector.SPOOL_KEEP_PASSES - 2):
            self.assertEqual(rig.run()["built"], 0)
        self.assertEqual([r["steam_id"] for r in rig.rows()], [SID_A])  # still waiting
        released = rig.run()  # the pass that lets the work file go
        self.assertEqual(released["built"], 0)
        self.assertIn("event=spool err=StateNotSaved why=Released", rig.logbuf.getvalue())
        self.assertFalse(os.path.lexists(os.path.join(rig.spool, hosted_spool.WORK)))
        self.assertEqual(rig.run()["built"], 1, rig.logbuf.getvalue())  # the next pass takes the new ask in and builds it
        self.assertEqual(sorted(r["steam_id"] for r in rig.rows()), sorted([SID_A, SID_B]))  # and the first player was built once, not again

    def test_a_state_file_that_saves_again_ends_the_keeping_at_once(self):
        rig = Rig(self)
        path = self.broken(rig)
        rig.ask(SID_A)
        rig.run()
        self.assertTrue(os.path.lexists(os.path.join(rig.spool, hosted_spool.WORK)))
        os.rmdir(path)
        rig.run()  # the queue saves: the work file has done its job
        self.assertFalse(os.path.lexists(os.path.join(rig.spool, hosted_spool.WORK)))
        self.assertEqual(rig.collector.work_kept, 0)
        rig.ask(SID_B)
        self.assertEqual(rig.run()["built"], 1)  # and the next ask is taken in on the next pass as usual

    def launch(self, rig):
        """A collector over the rig's folders, as a new process makes one (its own lock, nothing in memory but what its state file holds)."""
        rig.collector = hosted_collector.build_collector(rig.args, log=hosted_collector.Log(rig.logbuf), find=lambda: AGE,
                                                         sleep=rig.sleeps.append, clock=lambda: rig.now)
        self.addCleanup(self.die, rig.collector)
        return rig.collector

    @staticmethod
    def die(collector):
        """The process ends: the system releases its lock."""
        if collector.lock_fd is not None:
            os.close(collector.lock_fd)
            collector.lock_fd = None

    def test_the_work_file_a_stopped_process_left_is_read_in_full_by_the_next(self):
        rig = Rig(self)
        path = self.broken(rig)
        rig.ask(SID_A, SID_B)
        collector = self.launch(rig)
        self.assertEqual(collector.ingest(), (2, 0))
        self.die(collector)  # the process ends with nothing saved
        os.rmdir(path)
        later = self.launch(rig)  # a new process knows nothing of what the old one had in memory
        self.assertEqual(later.ingest(), (2, 0))
        self.assertEqual(sorted(q["s"] for q in later.queue), sorted([SID_A, SID_B]))

    def test_a_different_file_in_the_kept_files_place_is_read_in_full(self):
        rig = Rig(self)
        self.broken(rig)
        rig.ask(SID_A)
        collector = self.launch(rig)
        self.assertEqual(collector.ingest(), (1, 0))
        work = os.path.join(rig.spool, hosted_spool.WORK)
        rig.ask(SID_B, SID_C)  # another, longer file is made while the kept one is still there (so it has another inode) ...
        os.replace(os.path.join(rig.spool, hosted_spool.FILE), work)  # ... and put in its place: the offset of the first means nothing to it
        self.assertEqual(collector.ingest(), (2, 0))
        self.assertEqual(sorted(q["s"] for q in collector.queue), sorted([SID_A, SID_B, SID_C]))


if __name__ == "__main__":
    unittest.main()
