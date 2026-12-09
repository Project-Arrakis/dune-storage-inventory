"""A held spool file that grows while the collector reads it is read again before it is deleted (issue 241).

The collector keeps the spool's work file for one more pass as `requests.held-<N>`, reads what came after byte N and deletes it (issue 309).
An append that landed after that read, while the queue was being saved, was deleted with the file. The collector now checks the file's size
again right before the delete and reads what came after the last read first. These tests run the real collector against the real spool
folder. Every Steam id is built from parts so that no public-safety scan reads it as real.
"""
import os, sys, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import hosted_collector, hosted_spool  # noqa: E402
from test_hosted_collector import AGE, SID_A, SID_B, SID_C, Rig, line  # noqa: E402


def queued(collector):
    return sorted(q["s"] for q in collector.queue)


class HeldFileGrows(unittest.TestCase):
    def launch(self, rig):
        rig.collector = hosted_collector.build_collector(rig.args, log=hosted_collector.Log(rig.logbuf), find=lambda: AGE,
                                                         sleep=rig.sleeps.append, clock=lambda: rig.now)
        self.addCleanup(self.die, rig.collector)
        return rig.collector

    @staticmethod
    def die(collector):
        if collector.lock_fd is not None:
            os.close(collector.lock_fd)
            collector.lock_fd = None

    def held(self, rig):
        """One pass has taken in SID_A; its spool file is held for the next one. Returns the held file's path."""
        self.launch(rig)
        rig.ask(SID_A)
        rig.collector.ingest()
        (name,) = [n for n in os.listdir(rig.spool) if hosted_spool.held_offset(n) is not None]
        return os.path.join(rig.spool, name)

    @staticmethod
    def append_to(path, sid, now):
        with open(path, "ab") as f:
            f.write(line(sid, now))

    def test_an_append_that_lands_while_the_held_file_is_read_is_queued_in_the_same_pass(self):
        rig = Rig(self)
        path = self.held(rig)
        real, calls = hosted_spool.read_asks, []

        def read_then_append(p, now, start=0):
            found = real(p, now, start)
            calls.append(start)
            if len(calls) == 1:
                self.append_to(path, SID_B, rig.now)  # the write lands just after the read, before the file is deleted
            return found

        with mock.patch.object(hosted_spool, "read_asks", read_then_append):
            kept, _ = rig.collector.ingest()
        self.assertEqual(kept, 1)
        self.assertEqual(queued(rig.collector), sorted([SID_A, SID_B]))
        self.assertEqual(len(calls), 2)  # read again from where the file stood at the first read, not from the beginning
        self.assertEqual(calls[1], hosted_spool.held_offset(os.path.basename(path)))
        self.assertFalse(os.path.lexists(path))
        self.assertEqual(queued(self.restart(rig)), sorted([SID_A, SID_B]))  # and it is in the saved queue

    def restart(self, rig):
        self.die(rig.collector)
        return self.launch(rig)

    def test_an_append_that_lands_while_the_queue_is_saved_is_queued_in_the_same_pass(self):
        rig = Rig(self)
        path = self.held(rig)
        real, calls = hosted_collector.Collector.save_state, []

        def save_then_append(self):
            real(self)
            calls.append(1)
            if len(calls) == 1:  # the first save of the next pass is the held file's
                TestCase.append_to(path, SID_C, rig.now)

        TestCase = self
        with mock.patch.object(hosted_collector.Collector, "save_state", save_then_append):
            kept, _ = rig.collector.ingest()
        self.assertEqual(kept, 1)
        self.assertEqual(queued(rig.collector), sorted([SID_A, SID_C]))
        self.assertFalse(os.path.lexists(path))
        self.assertEqual(queued(self.restart(rig)), sorted([SID_A, SID_C]))

    def test_a_file_that_does_not_grow_is_read_once(self):
        rig = Rig(self)
        path = self.held(rig)
        real, calls = hosted_spool.read_asks, []

        def counted(p, now, start=0):
            calls.append(start)
            return real(p, now, start)

        with mock.patch.object(hosted_spool, "read_asks", counted):
            rig.collector.ingest()
        self.assertEqual(len(calls), 1)
        self.assertFalse(os.path.lexists(path))

    def test_a_writer_that_never_stops_is_read_at_most_the_set_number_of_times_and_the_file_is_then_deleted(self):
        rig = Rig(self)
        path = self.held(rig)
        real, calls = hosted_spool.read_asks, []

        def read_then_grow(p, now, start=0):
            found = real(p, now, start)
            calls.append(start)
            self.append_to(path, SID_B, rig.now)
            return found

        with mock.patch.object(hosted_spool, "read_asks", read_then_grow):
            rig.collector.ingest()
        self.assertEqual(len(calls), hosted_collector.SPOOL_REREADS)
        self.assertFalse(os.path.lexists(path))
        self.assertEqual(queued(rig.collector), sorted([SID_A, SID_B]))

    def test_a_save_that_fails_keeps_the_file_whatever_it_grew_by(self):
        rig = Rig(self)
        path = self.held(rig)
        self.append_to(path, SID_B, rig.now)
        state = os.path.join(rig.workdir, hosted_collector.STATE_FILE)
        os.remove(state)
        os.mkdir(state)  # the state file cannot be written: a folder is in its place
        kept, _ = rig.collector.ingest()
        self.assertEqual(kept, 1)
        self.assertTrue(os.path.lexists(path))  # kept: the queue holding the asks is only in memory
        self.assertIn("event=spool err=StateNotSaved", rig.logbuf.getvalue())


if __name__ == "__main__":
    unittest.main()
