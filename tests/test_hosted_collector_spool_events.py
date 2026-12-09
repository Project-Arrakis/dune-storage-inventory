"""A spool file that cannot be read is kept, spool failures are failing passes, and a work folder that cannot be written is a plain refusal (issue 327).

The collector deleted a held spool file that could not be read, with every ask in it, pass after pass, and said nothing the watcher could
count; a work folder that cannot be written ended the start with a traceback. These tests run the real collector against the real spool
folder, and feed its log to the real watcher. Every Steam id is built from parts so that no public-safety scan reads it as real.
"""
import os, stat, sys, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import flag_watcher, hosted_collector, hosted_spool  # noqa: E402
from test_hosted_collector import AGE, SID_A, SID_B, Rig, line  # noqa: E402


def queued(collector):
    return sorted(q["s"] for q in collector.queue)


def names(rig):
    return sorted(os.listdir(rig.spool))


class UnreadableSpoolFile(unittest.TestCase):
    @staticmethod
    def read(path):
        with open(path, "rb") as f:
            return f.read()

    def unreadable(self, rig, until=None):
        """read_asks raises for every spool file (or until `until` calls have been made), as for a file whose mode the portal has not set."""
        real, calls = hosted_spool.read_asks, []

        def read(*args):
            calls.append(1)
            if until is None or len(calls) <= until:
                raise PermissionError("not readable")
            return real(*args)

        return mock.patch.object(hosted_spool, "read_asks", read)

    def test_a_held_file_that_cannot_be_read_stays_and_is_set_aside_after_three_passes(self):
        rig = Rig(self)
        rig.start()
        rig.ask(SID_A)
        original = self.read(os.path.join(rig.spool, hosted_spool.FILE))
        with self.unreadable(rig):
            rig.collector.ingest()  # pass 1: not readable, held from byte 0
            self.assertEqual(names(rig), ["requests.held-0"])
            for _ in range(hosted_collector.SPOOL_KEEP_PASSES - 1):
                rig.collector.ingest()  # passes 2 and 3: tried again, and it stays
                self.assertEqual(names(rig), ["requests.held-0"])
            self.assertEqual(self.read(os.path.join(rig.spool, "requests.held-0")), original)
            rig.collector.ingest()  # the pass that gives up: the file is set aside, not deleted
        self.assertEqual(names(rig), [hosted_spool.UNREADABLE])
        self.assertEqual(self.read(os.path.join(rig.spool, hosted_spool.UNREADABLE)), original)  # every ask is still in it
        self.assertIn("event=spool err=Unreadable why=SetAside", rig.logbuf.getvalue())
        self.assertEqual(rig.collector.held_kept, 0)

    def test_new_asks_are_taken_in_while_an_unreadable_file_is_kept(self):
        rig = Rig(self)
        rig.start()
        rig.ask(SID_A)
        with self.unreadable(rig, until=1):  # only the first read fails
            rig.collector.ingest()
        rig.ask(SID_B)
        rig.collector.ingest()  # the kept file is readable now: its asks are queued, and the new file's too
        self.assertEqual(queued(rig.collector), sorted([SID_A, SID_B]))
        self.assertNotIn(hosted_spool.UNREADABLE, names(rig))

    def test_a_newer_set_aside_file_replaces_the_older_one_and_there_is_never_more_than_one(self):
        rig = Rig(self)
        rig.start()
        for sid in (SID_A, SID_B):
            rig.ask(sid)
            with self.unreadable(rig):
                for _ in range(hosted_collector.SPOOL_KEEP_PASSES + 1):
                    rig.collector.ingest()
        self.assertEqual(names(rig), [hosted_spool.UNREADABLE])
        with open(os.path.join(rig.spool, hosted_spool.UNREADABLE), "rb") as f:
            self.assertIn(SID_B.encode(), f.read())

    def test_a_link_in_the_place_of_a_held_file_is_not_set_aside_but_removed(self):
        rig = Rig(self)
        rig.start()
        path = os.path.join(rig.spool, "requests.held-0")
        os.symlink(os.path.join(rig.work, "nowhere"), path)
        rig.collector.ingest()
        self.assertEqual(names(rig), [])

    def test_the_pass_says_it_failed_and_the_watcher_speaks_after_three_such_passes(self):
        rig = Rig(self)
        rig.start()
        rig.ask(SID_A)
        with self.unreadable(rig):
            for _ in range(2):
                rig.run()
            self.assertEqual(rig.logbuf.getvalue().count("event=run-stopped err=SpoolFailed"), 2)
            said = []
            watcher = flag_watcher.Watcher(said.append, clock=lambda: 0)
            texts = [t for text in rig.logbuf.getvalue().splitlines() for t in watcher.texts_for(text)]
            self.assertEqual(texts, [])  # two failing passes are not yet said
            rig.logbuf.truncate(0)
            rig.logbuf.seek(0)
            rig.run()
        texts = [t for text in rig.logbuf.getvalue().splitlines() for t in watcher.texts_for(text)]
        self.assertEqual(texts, [flag_watcher.COLLECTOR_TEXTS["passes-failing"]])

    def test_a_clean_pass_says_nothing_about_the_spool(self):
        rig = Rig(self)
        rig.ask(SID_A)
        rig.run()
        rig.run()
        self.assertNotIn("SpoolFailed", rig.logbuf.getvalue())

    def test_a_rename_that_fails_is_a_failing_pass(self):
        rig = Rig(self)
        rig.start()
        rig.ask(SID_A)
        with mock.patch.object(os, "rename", side_effect=PermissionError("no")):
            rig.run()
        self.assertIn("event=spool err=RenameFailed", rig.logbuf.getvalue())
        self.assertIn("event=run-stopped err=SpoolFailed", rig.logbuf.getvalue())

    def test_a_remove_that_fails_is_a_failing_pass(self):
        rig = Rig(self)
        rig.start()
        held = os.path.join(rig.spool, "requests.held-0")
        os.mkdir(held)  # a folder that is not empty cannot be removed by the collector
        with open(os.path.join(held, "x"), "wb") as f:
            f.write(b"x")
        self.addCleanup(lambda: os.path.isdir(held) and (os.remove(os.path.join(held, "x")), os.rmdir(held)))
        rig.run()
        self.assertIn("event=spool err=RemoveFailed", rig.logbuf.getvalue())
        self.assertIn("event=run-stopped err=SpoolFailed", rig.logbuf.getvalue())

    def test_a_queue_that_cannot_be_saved_is_a_failing_pass(self):
        rig = Rig(self)
        rig.start()
        rig.ask(SID_A)
        os.mkdir(os.path.join(rig.workdir, hosted_collector.STATE_FILE))
        rig.run()
        self.assertIn("event=spool err=StateNotSaved", rig.logbuf.getvalue())
        self.assertIn("event=run-stopped err=SpoolFailed", rig.logbuf.getvalue())


class WorkFolderCannotBeWritten(unittest.TestCase):
    def test_a_lock_file_that_cannot_be_made_is_a_plain_refusal(self):
        rig = Rig(self)
        with mock.patch.object(hosted_collector.Collector, "lock", side_effect=PermissionError("no")):
            with self.assertRaises(hosted_collector.StartError) as caught:
                hosted_collector.build_collector(rig.args, log=hosted_collector.Log(rig.logbuf), find=lambda: AGE)
        self.assertEqual(str(caught.exception), "the work folder cannot be written")

    @unittest.skipIf(not hasattr(os, "geteuid") or os.geteuid() == 0, "the owner of the folder can always write it")
    def test_a_work_folder_without_write_access_is_a_plain_refusal(self):
        rig = Rig(self)
        os.chmod(rig.workdir, 0o500)
        self.addCleanup(os.chmod, rig.workdir, stat.S_IRWXU)
        with self.assertRaises(hosted_collector.StartError) as caught:
            hosted_collector.build_collector(rig.args, log=hosted_collector.Log(rig.logbuf), find=lambda: AGE)
        self.assertEqual(str(caught.exception), "the work folder cannot be written")


if __name__ == "__main__":
    unittest.main()
