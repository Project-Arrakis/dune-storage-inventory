"""Asks read from the spool survive a stop, a kill or a crash of the collector (issue 241).

The collector used to delete the spool's work file as soon as it had read it, and saved its own queue only at the end of the pass, and it
did not handle the stop signal. A restart, a stop, a memory kill or a crash in the middle of a pass lost every ask read in that pass, and the
portal does not ask again for 30 minutes. These tests run the real collector against the stand-in console and the real spool folder. Every
Steam id is built from parts so that no public-safety scan reads it as real.
"""
import os, signal, sys, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import hosted_collector, hosted_pilot, hosted_spool  # noqa: E402
from test_hosted_collector import AGE, SID_A, SID_B, SID_C, Rig, line  # noqa: E402


def queued(collector):
    return sorted(q["s"] for q in collector.queue)


class SpoolAsksSurvive(unittest.TestCase):
    def launch(self, rig, sleep=None):
        """A collector over the rig's folders, as a new process makes one (its own lock, its own queue read from the work folder)."""
        rig.collector = hosted_collector.build_collector(rig.args, log=hosted_collector.Log(rig.logbuf), find=lambda: AGE,
                                                         sleep=sleep or rig.sleeps.append, clock=lambda: rig.now)
        self.addCleanup(self.die, rig.collector)
        return rig.collector

    @staticmethod
    def die(collector):
        """The process ends: the system releases its lock."""
        if collector.lock_fd is not None:
            os.close(collector.lock_fd)
            collector.lock_fd = None

    def restart(self, rig):
        self.die(rig.collector)
        return self.launch(rig)

    def test_asks_read_from_the_spool_are_queued_at_the_next_start_when_the_process_dies_right_after_the_read(self):
        rig = Rig(self)
        self.launch(rig)
        rig.ask(SID_A, SID_B, SID_C)
        kept, refused = rig.collector.ingest()  # the pass is cut here: before its first build, before its own save at the end of the pass
        self.assertEqual((kept, refused), (3, 0))
        self.assertFalse(os.path.lexists(os.path.join(rig.spool, hosted_spool.WORK)))  # the spool's own file is gone, as ever
        again = self.restart(rig)
        self.assertEqual(queued(again), sorted([SID_A, SID_B, SID_C]))
        counts = rig.run()  # and the next pass answers them
        self.assertEqual((counts["built"], counts["dropped"]), (2, 1), rig.logbuf.getvalue())  # SID_C is not on the console

    def test_the_work_file_stays_until_the_queue_is_saved_and_a_save_that_fails_loses_nothing(self):
        rig = Rig(self)
        self.launch(rig)
        rig.ask(SID_A)
        os.mkdir(os.path.join(rig.workdir, hosted_collector.STATE_FILE))  # the state file cannot be written: a folder is in its place
        kept, _ = rig.collector.ingest()
        self.assertEqual(kept, 1)
        self.assertTrue(os.path.lexists(os.path.join(rig.spool, hosted_spool.WORK)))  # not removed: it is all that holds the ask
        self.assertIn("event=spool err=StateNotSaved", rig.logbuf.getvalue())
        os.rmdir(os.path.join(rig.workdir, hosted_collector.STATE_FILE))
        again = self.restart(rig)  # a restart: nothing in memory, so the work file is read in full
        kept, _ = again.ingest()
        self.assertEqual(kept, 1)
        self.assertEqual(queued(self.restart(rig)), [SID_A])
        self.assertFalse(os.path.lexists(os.path.join(rig.spool, hosted_spool.WORK)))

    def test_an_ask_read_twice_is_one_ask(self):
        rig = Rig(self)
        self.launch(rig)
        rig.ask(SID_A)
        os.mkdir(os.path.join(rig.workdir, hosted_collector.STATE_FILE))
        rig.collector.ingest()
        rig.collector.ingest()  # the work file is read again with the ask already waiting
        self.assertEqual(queued(rig.collector), [SID_A])

    def test_an_ask_appended_while_the_work_file_is_taken_in_is_not_lost(self):
        rig = Rig(self)
        self.launch(rig)
        rig.ask(SID_A)
        work = os.path.join(rig.spool, hosted_spool.WORK)
        real, late = hosted_spool.read_asks, []

        def read_then_append(path, now, start=0):
            found = real(path, now, start)  # the real read ...
            if not late:  # ... and then an append that was already under way when the file was renamed lands in it
                late.append(1)
                with open(work, "ab") as f:
                    f.write(line(SID_B, rig.now))
            return found

        with mock.patch.object(hosted_spool, "read_asks", read_then_append):
            kept, refused = rig.collector.ingest()
        self.assertEqual((kept, refused), (2, 0))
        self.assertEqual(queued(rig.collector), sorted([SID_A, SID_B]))
        self.assertEqual(queued(self.restart(rig)), sorted([SID_A, SID_B]))

    def sentinel(self):
        """What SIGTERM does until the collector installs its own handler: nothing but a note, so a collector that ignores the signal runs on."""
        seen = []
        before = signal.signal(signal.SIGTERM, lambda *args: seen.append(1))
        self.addCleanup(signal.signal, signal.SIGTERM, before)
        return seen

    def test_a_work_file_that_keeps_growing_is_read_at_most_the_set_number_of_times_and_then_removed(self):
        rig = Rig(self)
        self.launch(rig)
        rig.ask(SID_A)
        work = os.path.join(rig.spool, hosted_spool.WORK)
        real, reads = hosted_spool.read_asks, []

        def read_then_grow(path, now, start=0):
            found = real(path, now, start)
            reads.append(1)
            with open(work, "ab") as f:  # a writer that never stops
                f.write(line(SID_B, rig.now))
            return found

        with mock.patch.object(hosted_spool, "read_asks", read_then_grow):
            kept, _ = rig.collector.ingest()
        self.assertEqual(len(reads), hosted_collector.SPOOL_REREADS)
        self.assertFalse(os.path.lexists(work))  # the loop ended and the file went: it is bounded, whatever a writer does
        self.assertEqual(queued(rig.collector), sorted([SID_A, SID_B]))
        self.assertEqual(kept, 2)

    def test_the_stop_signal_ends_a_pass_with_the_queue_saved_and_nothing_built_twice(self):
        rig = Rig(self)
        rig.ask(SID_A, SID_B)
        self.sentinel()
        stops = []

        def pause_then_stop(seconds):  # the collector's pause before its second console read: the signal arrives in the middle of the pass
            if not stops:
                stops.append(1)
                signal.raise_signal(signal.SIGTERM)

        collector = self.launch(rig, pause_then_stop)

        def no_wait_after_the_pass(seconds):  # a collector that ignored the signal would finish the pass and come here: the test fails, it does not hang
            self.fail("the pass was not cut by the stop signal")

        status = hosted_collector.serve(collector, interval=1, once=False, sleep=no_wait_after_the_pass)
        self.assertEqual((status, stops), (0, [1]))
        self.assertEqual(rig.rows(), [], rig.logbuf.getvalue())  # the pass was cut: nothing was built
        self.assertIn("event=stopped why=Signal", rig.logbuf.getvalue())
        self.assertEqual(queued(self.restart(rig)), sorted([SID_A, SID_B]))  # both asks are still waiting

    def test_a_stop_while_the_collector_waits_for_the_next_pass_ends_it_at_once(self):
        rig = Rig(self)
        self.launch(rig)
        self.sentinel()
        waits = []

        def wait_then_stop(seconds):  # the collector's wait between passes
            waits.append(seconds)
            self.assertLess(len(waits), 3, "the collector went on waiting after the stop signal")
            signal.raise_signal(signal.SIGTERM)

        self.assertEqual(hosted_collector.serve(rig.collector, interval=60, sleep=wait_then_stop), 0)
        self.assertEqual(waits, [60])  # it went to wait once and the stop ended the wait

    def test_a_stop_just_after_the_link_table_is_written_keeps_the_dataset_the_new_row_names(self):
        rig = Rig(self, refresh_hours=4)
        self.launch(rig)
        rig.ask(SID_A)
        before = signal.signal(signal.SIGTERM, hosted_collector.stop_on_term)
        self.addCleanup(signal.signal, signal.SIGTERM, before)
        real = hosted_pilot.atomic_write

        def write_then_stop(path, data, mode):
            real(path, data, mode)  # the real write: the table is replaced and synced ...
            if path == rig.links:
                signal.raise_signal(signal.SIGTERM)  # ... and the stop lands on the way out of it

        with mock.patch.object(hosted_pilot, "atomic_write", write_then_stop), self.assertRaises(KeyboardInterrupt):
            rig.collector.run_once()
        (row,) = rig.rows()  # the player's row is committed ...
        self.assertTrue(os.path.isfile(os.path.join(rig.datasets, row["dataset"])), rig.logbuf.getvalue())  # ... so its file is still there
        again = self.restart(rig)  # and the next start picks the dataset up for refreshing (adoption), as it does any hand-made one
        self.assertEqual(rig.run()["adopted"], 1, rig.logbuf.getvalue())
        self.assertIn(row["dataset"], again.built)

    def test_a_stop_before_the_row_is_written_still_removes_the_dataset_file_nothing_names(self):
        rig = Rig(self)
        self.launch(rig)
        rig.ask(SID_A)
        before = signal.signal(signal.SIGTERM, hosted_collector.stop_on_term)
        self.addCleanup(signal.signal, signal.SIGTERM, before)
        real = hosted_pilot.atomic_write

        def write_then_stop(path, data, mode):
            real(path, data, mode)
            if path.startswith(rig.datasets):  # the dataset file is on disk, the table is not yet written
                signal.raise_signal(signal.SIGTERM)

        with mock.patch.object(hosted_pilot, "atomic_write", write_then_stop), self.assertRaises(KeyboardInterrupt):
            rig.collector.run_once()
        self.assertEqual(rig.rows(), [])
        self.assertEqual([n for n in os.listdir(rig.datasets)], [])  # no file without a row
        self.assertEqual(queued(rig.collector), [SID_A])  # and the ask still waits

    def test_a_refused_key_still_ends_with_status_three(self):
        rig = Rig(self)
        self.launch(rig)
        rig.fake.override["/api/players/search"] = (401, {"error": "Invalid API key."})
        self.sentinel()
        rig.ask(SID_A)
        self.assertEqual(hosted_collector.serve(rig.collector, interval=1), 3)
        self.assertIn("event=stopped err=KeyRefused", rig.logbuf.getvalue())


if __name__ == "__main__":
    unittest.main()
