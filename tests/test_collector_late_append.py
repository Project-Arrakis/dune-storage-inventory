"""An ask appended while the spool file is handed over to the collector is not lost (issue 309, the rest of issue 241).

The collector read the spool's work file, saved its queue and deleted the file after one last size check. An append that was already under
way when the portal's file was renamed, and landed in it after that check, was lost; so was an ask that landed in a file the collector had
found unreadable for a moment (the portal creates the file and then sets its mode). The collector now keeps the file for one more pass as
`requests.held-<N>` (N: the bytes already in its saved queue) and reads what came after byte N before it deletes it. These tests run the
real collector against the stand-in console and the real spool folder. Every Steam id is built from parts so that no public-safety scan
reads it as real.
"""
import os, sys, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import hosted_collector, hosted_spool  # noqa: E402
from test_hosted_collector import AGE, SID_A, SID_B, SID_C, Rig, line  # noqa: E402


def queued(collector):
    return sorted(q["s"] for q in collector.queue)


def held_files(rig):
    return sorted(n for n in os.listdir(rig.spool) if hosted_spool.held_offset(n) is not None)


class LateAppend(unittest.TestCase):
    def launch(self, rig):
        """A collector over the rig's folders, as a new process makes one (its own lock, its own queue read from the work folder)."""
        rig.collector = hosted_collector.build_collector(rig.args, log=hosted_collector.Log(rig.logbuf), find=lambda: AGE,
                                                         sleep=rig.sleeps.append, clock=lambda: rig.now)
        self.addCleanup(self.die, rig.collector)
        return rig.collector

    @staticmethod
    def die(collector):
        if collector.lock_fd is not None:
            os.close(collector.lock_fd)
            collector.lock_fd = None

    def restart(self, rig):
        self.die(rig.collector)
        return self.launch(rig)

    @staticmethod
    def append_to(path, *sids, now):
        with open(path, "ab") as f:
            for sid in sids:
                f.write(line(sid, now))

    def test_an_append_that_lands_after_the_last_size_check_is_queued_at_the_next_pass(self):
        rig = Rig(self)
        self.launch(rig)
        rig.ask(SID_A)
        work, real, calls = os.path.join(rig.spool, hosted_spool.WORK), hosted_collector.Collector.spool_size, []

        def size_then_late_append(path):
            value = real(path)
            calls.append(1)
            if len(calls) == 2:  # the check that ends the read loop: the portal's write lands just after it, before the file is moved on
                self.append_to(work, SID_B, now=rig.now)
            return value

        with mock.patch.object(hosted_collector.Collector, "spool_size", staticmethod(size_then_late_append)):
            kept, _ = rig.collector.ingest()
        self.assertEqual((kept, queued(rig.collector)), (1, [SID_A]))
        files = os.listdir(rig.spool)  # the file is held, not deleted (checked below)
        kept, _ = rig.collector.ingest()  # the next pass reads what came after the queued part
        self.assertEqual((kept, queued(rig.collector)), (1, sorted([SID_A, SID_B])))
        self.assertEqual(len(files), 1)
        self.assertEqual(os.listdir(rig.spool), [])  # and only then is it deleted
        self.assertEqual(queued(self.restart(rig)), sorted([SID_A, SID_B]))  # the late ask is in the saved queue

    def test_a_file_that_cannot_be_read_for_a_moment_is_read_at_the_next_pass(self):
        rig = Rig(self)
        self.launch(rig)
        rig.ask(SID_A)
        real, calls = hosted_spool.read_asks, []

        def unreadable_once(*args):
            calls.append(1)
            if len(calls) == 1:
                raise PermissionError("the portal has not yet set the file's mode")
            return real(*args)

        with mock.patch.object(hosted_spool, "read_asks", unreadable_once):
            kept, refused = rig.collector.ingest()
        self.assertEqual((kept, refused), (0, 1))
        self.assertIn("event=spool err=Unreadable", rig.logbuf.getvalue())
        files = os.listdir(rig.spool)  # held from byte 0: nothing of it is queued (checked below)
        kept, _ = rig.collector.ingest()
        self.assertEqual((kept, queued(rig.collector)), (1, [SID_A]))
        self.assertEqual([hosted_spool.held_offset(n) for n in files], [0])
        self.assertEqual(os.listdir(rig.spool), [])

    def test_a_whole_pass_after_a_pass_builds_the_ask_that_came_late(self):
        rig = Rig(self)
        rig.ask(SID_A)
        self.assertEqual(rig.run()["built"], 1, rig.logbuf.getvalue())
        (name,) = held_files(rig)
        self.append_to(os.path.join(rig.spool, name), SID_B, now=rig.now)  # a write that landed in the file after the collector had finished with it
        self.assertEqual(rig.run()["built"], 1, rig.logbuf.getvalue())
        self.assertEqual(sorted(r["steam_id"] for r in rig.rows()), sorted([SID_A, SID_B]))
        self.assertEqual(held_files(rig), [])

    def test_a_restart_reads_the_held_file_from_where_the_queue_ends_so_an_answered_ask_is_not_asked_again(self):
        rig = Rig(self)
        self.launch(rig)
        rig.ask(SID_A, SID_B)
        rig.collector.ingest()
        (name,) = held_files(rig)
        self.assertEqual(hosted_spool.held_offset(name), os.path.getsize(os.path.join(rig.spool, name)))  # everything read is queued
        rig.collector.queue = []  # both asks were answered
        rig.collector.save_state()
        self.append_to(os.path.join(rig.spool, name), SID_C, now=rig.now)  # one more landed in the file
        again = self.restart(rig)
        kept, refused = again.ingest()
        self.assertEqual((kept, refused), (1, 0))
        self.assertEqual(queued(again), [SID_C])  # not A and B again
        self.assertEqual(os.listdir(rig.spool), [])

    def test_a_held_file_stays_when_the_queue_cannot_be_saved_and_is_read_from_the_same_place_again(self):
        rig = Rig(self)
        self.launch(rig)
        rig.ask(SID_A)
        rig.collector.ingest()
        (name,) = held_files(rig)
        self.append_to(os.path.join(rig.spool, name), SID_B, now=rig.now)
        state = os.path.join(rig.workdir, hosted_collector.STATE_FILE)
        os.remove(state)
        os.mkdir(state)  # the state file cannot be written: a folder is in its place
        kept, _ = rig.collector.ingest()
        self.assertEqual(kept, 1)
        self.assertIn("event=spool err=StateNotSaved", rig.logbuf.getvalue())
        self.assertIn(name, os.listdir(rig.spool))  # not deleted: it is all that holds the ask
        os.rmdir(state)
        kept, _ = rig.collector.ingest()
        self.assertEqual((kept, queued(rig.collector)), (0, sorted([SID_A, SID_B])))  # read again, queued once
        self.assertEqual(os.listdir(rig.spool), [])

    def test_a_state_file_that_cannot_be_saved_for_twice_the_number_of_passes_leaves_no_held_file_behind(self):
        rig = Rig(self)
        self.launch(rig)
        rig.ask(SID_A)
        rig.collector.ingest()
        self.assertEqual(len(held_files(rig)), 1)
        state = os.path.join(rig.workdir, hosted_collector.STATE_FILE)
        os.remove(state)
        os.mkdir(state)  # the state file cannot be written from now on
        for _ in range(2 * hosted_collector.SPOOL_KEEP_PASSES):
            rig.ask(SID_B)
            rig.collector.ingest()
        self.assertEqual(held_files(rig), [])  # let go after the set number of passes, like the work file: nothing piles up
        self.assertIn("event=spool err=StateNotSaved why=Released", rig.logbuf.getvalue())

    def test_two_held_files_are_both_read_in_one_pass_whatever_their_names_sort_like(self):
        for swap in (False, True):
            rig = Rig(self)
            self.launch(rig)
            first = line(SID_C, rig.now)  # an ask that was already read: the held names say so
            ids = (SID_B, SID_A) if swap else (SID_A, SID_B)  # which file holds which ask changes with `swap`, the names do not
            for name, sid, before in ((hosted_spool.held_name(0), ids[0], b""), (hosted_spool.held_name(len(first)), ids[1], first)):  # "-0" sorts before "-<length>"
                with open(os.path.join(rig.spool, name), "wb") as f:
                    f.write(before + line(sid, rig.now))
            kept, _ = rig.collector.ingest()
            self.assertEqual((kept, queued(rig.collector)), (2, sorted([SID_A, SID_B])), swap)  # not SID_C: it is before the offset
            self.assertEqual(os.listdir(rig.spool), [])
            self.die(rig.collector)

    def test_a_held_file_of_the_name_the_work_file_would_get_is_read_before_it_is_replaced(self):
        rig = Rig(self)
        self.launch(rig)
        rig.ask(SID_A)
        size = os.path.getsize(os.path.join(rig.spool, hosted_spool.FILE))
        with open(os.path.join(rig.spool, hosted_spool.held_name(size)), "wb") as f:
            f.write(line(SID_B, rig.now) + line(SID_C, rig.now))  # something is already held under the name the work file will get
        with mock.patch.object(hosted_collector.Collector, "held_over", lambda self, now: (0, 0)):  # as if the start of the pass had not read it
            kept, _ = rig.collector.ingest()
        self.assertEqual((kept, queued(rig.collector)), (2, sorted([SID_A, SID_C])))  # its tail is queued; the work file's ask too
        (name,) = held_files(rig)
        with open(os.path.join(rig.spool, name), "rb") as f:
            self.assertEqual(f.read(), line(SID_A, rig.now))  # and the work file now holds the name
        self.assertEqual(queued(self.restart(rig)), sorted([SID_A, SID_C]))

    def test_a_link_a_pipe_or_a_folder_in_the_files_place_is_cleared_at_once_and_not_held(self):
        rig = Rig(self)
        self.launch(rig)
        os.mkdir(os.path.join(rig.spool, hosted_spool.FILE))
        rig.collector.ingest()
        self.assertEqual(os.listdir(rig.spool), [])
        os.mkdir(os.path.join(rig.spool, hosted_spool.HELD + "0"))  # and a folder put where a held file would be
        rig.collector.ingest()
        self.assertEqual(os.listdir(rig.spool), [])

    def test_a_name_that_is_not_a_held_files_is_left_alone(self):
        rig = Rig(self)
        self.launch(rig)
        names = [hosted_spool.HELD, hosted_spool.HELD + "abc", hosted_spool.HELD + "1" * 10, hosted_spool.HELD + "-1", hosted_spool.HELD + "1.json",
                 "requests.held", "x" + hosted_spool.HELD + "1"]
        for name in names:
            with open(os.path.join(rig.spool, name), "wb") as f:
                f.write(line(SID_C, rig.now))
        rig.ask(SID_A)
        kept, _ = rig.collector.ingest()
        self.assertEqual((kept, queued(rig.collector)), (1, [SID_A]))
        self.assertTrue(all(os.path.exists(os.path.join(rig.spool, n)) for n in names))

    def test_read_asks_starts_where_it_is_told_and_the_held_name_round_trips(self):
        rig = Rig(self)
        path = os.path.join(rig.spool, "one")
        first = line(SID_A, rig.now)
        with open(path, "wb") as f:
            f.write(first + line(SID_B, rig.now))
        self.assertEqual([s for s, _ in hosted_spool.read_asks(path, int(rig.now))[0]], [SID_A, SID_B])
        self.assertEqual(hosted_spool.read_asks(path, int(rig.now), len(first)), ([(SID_B, int(rig.now))], 0))
        self.assertEqual(hosted_spool.read_asks(path, int(rig.now), 10 ** 6), ([], 0))
        self.assertEqual(hosted_spool.held_offset(hosted_spool.held_name(1234)), 1234)
        self.assertIsNone(hosted_spool.held_offset(hosted_spool.WORK))


if __name__ == "__main__":
    unittest.main()
