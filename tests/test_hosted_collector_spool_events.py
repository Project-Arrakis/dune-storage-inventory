"""A spool file that cannot be read is kept, spool failures are failing passes, and a work folder that cannot be written is a plain refusal (issue 327).

The collector deleted a held spool file that could not be read, with every ask in it, pass after pass, and said nothing the watcher could
count; a work folder that cannot be written ended the start with a traceback. These tests run the real collector against the real spool
folder, and feed its log to the real watcher. Every Steam id is built from parts so that no public-safety scan reads it as real.
"""
import errno, os, stat, sys, unittest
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
            self.assertNotIn(flag_watcher.COLLECTOR_TEXTS["passes-failing"], texts)  # two failing passes are not yet said (the events have their own texts)
            rig.logbuf.truncate(0)
            rig.logbuf.seek(0)
            rig.run()
        texts = [t for text in rig.logbuf.getvalue().splitlines() for t in watcher.texts_for(text)]
        self.assertEqual([t for t in texts if t == flag_watcher.COLLECTOR_TEXTS["passes-failing"]], [flag_watcher.COLLECTOR_TEXTS["passes-failing"]])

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


class SetAsideFile(unittest.TestCase):
    def test_the_set_aside_file_is_removed_once_it_is_older_than_a_request_may_be(self):
        rig = Rig(self)
        rig.start()
        path = os.path.join(rig.spool, hosted_spool.UNREADABLE)
        with open(path, "wb") as f:
            f.write(line(SID_A, rig.now))
        os.utime(path, (rig.now - hosted_spool.MAX_AGE + 600, rig.now - hosted_spool.MAX_AGE + 600))
        rig.collector.ingest()
        self.assertTrue(os.path.lexists(path))  # not yet 24 hours
        os.utime(path, (rig.now - hosted_spool.MAX_AGE - 5, rig.now - hosted_spool.MAX_AGE - 5))
        rig.collector.ingest()
        self.assertFalse(os.path.lexists(path))

    def test_a_link_or_a_folder_at_the_set_aside_name_is_removed(self):
        rig = Rig(self)
        rig.start()
        path = os.path.join(rig.spool, hosted_spool.UNREADABLE)
        os.symlink(os.path.join(rig.work, "nowhere"), path)
        rig.collector.ingest()
        self.assertFalse(os.path.lexists(path))
        os.mkdir(path)
        rig.collector.ingest()
        self.assertFalse(os.path.lexists(path))

    def test_an_unreadable_file_that_cannot_be_set_aside_is_not_overwritten_by_the_next_one(self):
        rig = Rig(self)
        rig.start()
        rig.ask(SID_A)
        size = os.path.getsize(os.path.join(rig.spool, hosted_spool.FILE))
        held = os.path.join(rig.spool, hosted_spool.held_name(size))  # a held file under the very name the new work file would get
        with open(held, "wb") as f:
            f.write(line(SID_B, rig.now))
        real_read, real_replace = hosted_spool.read_asks, os.replace

        def read(path, *args):
            if os.path.basename(path).startswith(hosted_spool.HELD):
                raise PermissionError("not readable")
            return real_read(path, *args)

        def replace(src, dst, *args, **kwargs):
            if os.path.basename(dst) == hosted_spool.UNREADABLE:
                raise PermissionError("no")
            return real_replace(src, dst, *args, **kwargs)

        with mock.patch.object(hosted_spool, "read_asks", read), mock.patch.object(os, "replace", replace):
            rig.collector.ingest()
            with open(held, "rb") as f:
                self.assertEqual(f.read(), line(SID_B, rig.now))  # not replaced unread
            self.assertTrue(os.path.lexists(os.path.join(rig.spool, hosted_spool.WORK)))  # the work file waits
            self.assertEqual(queued(rig.collector), [SID_A])  # its asks are in the queue
            self.assertIn("event=spool err=RenameFailed", rig.logbuf.getvalue())
            for _ in range(hosted_collector.SPOOL_KEEP_PASSES - 1):
                rig.collector.ingest()
        self.assertFalse(os.path.lexists(os.path.join(rig.spool, hosted_spool.WORK)))  # after a few passes it goes, so that new asks are taken in
        self.assertTrue(os.path.lexists(held))  # and the unread file is still there


class TheWatcherHearsIt(unittest.TestCase):
    """The collector's real log lines for these failures reach the alert watcher as their fixed texts (issue 366)."""

    @staticmethod
    def heard(rig):
        said = []
        watcher = flag_watcher.Watcher(lambda text: said.append(text) or None, clock=lambda: 0)
        for text in rig.logbuf.getvalue().splitlines():
            watcher.handle(text)
        return said

    def test_an_unreadable_file_then_the_set_aside_are_said_once_each(self):
        rig = Rig(self)
        rig.start()
        rig.ask(SID_A)

        def read(*args):
            raise PermissionError("not readable")

        with mock.patch.object(hosted_spool, "read_asks", read):
            for _ in range(hosted_collector.SPOOL_KEEP_PASSES + 2):
                rig.run()
        T = flag_watcher.COLLECTOR_TEXTS
        self.assertEqual(self.heard(rig), [T["spool-unreadable"], T["spool-failed"], T["passes-failing"], T["spool-set-aside"]])

    def test_a_rename_that_fails_is_said(self):
        rig = Rig(self)
        rig.start()
        rig.ask(SID_A)
        with mock.patch.object(os, "rename", side_effect=PermissionError("no")):
            rig.run()
        self.assertEqual(self.heard(rig), [flag_watcher.COLLECTOR_TEXTS["spool-rename-failed"], flag_watcher.COLLECTOR_TEXTS["spool-failed"]])

    def test_a_remove_that_fails_is_said(self):
        rig = Rig(self)
        rig.start()
        held = os.path.join(rig.spool, "requests.held-0")
        os.mkdir(held)
        with open(os.path.join(held, "x"), "wb") as f:
            f.write(b"x")
        self.addCleanup(lambda: os.path.isdir(held) and (os.remove(os.path.join(held, "x")), os.rmdir(held)))
        rig.run()
        self.assertEqual(self.heard(rig), [flag_watcher.COLLECTOR_TEXTS["spool-remove-failed"], flag_watcher.COLLECTOR_TEXTS["spool-failed"]])

    def test_a_state_file_that_cannot_be_read_is_said_at_the_start(self):
        rig = Rig(self)
        with open(os.path.join(rig.workdir, hosted_collector.STATE_FILE), "w", encoding="utf-8") as f:
            f.write("not json")
        rig.start()
        self.assertIn("event=state-reset err=Unreadable", rig.logbuf.getvalue())
        self.assertEqual(self.heard(rig), [flag_watcher.COLLECTOR_TEXTS["state-reset"]])


class WorkFolderCannotBeWritten(unittest.TestCase):
    def test_any_other_error_on_the_lock_file_has_its_own_plain_text(self):
        rig = Rig(self)
        with mock.patch.object(hosted_collector.Collector, "lock", side_effect=OSError(errno.EMFILE, "too many open files")):
            with self.assertRaises(hosted_collector.StartError) as caught:
                hosted_collector.build_collector(rig.args, log=hosted_collector.Log(rig.logbuf), find=lambda: AGE)
        self.assertEqual(str(caught.exception), "the lock file in the work folder cannot be opened")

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
