"""The file that atomic_write makes takes its folder's group (issue 319).

The portal rewrites the revoked list by writing a new file and renaming it over the old one. In a folder without the group bit (setgid) the
new file takes the writer's own primary group, so the collector, which is in the folder's group and not in that one, could not read it
after the first deletion and refused every build. atomic_write now gives the new file the folder's group when the two differ and the
process may. Two kinds of test: one that needs no privilege (the group change is observed through a stand-in for the system call), and one
that makes a real folder in a second group of the running user and looks at the real file.
"""
import os, shutil, stat, sys, tempfile, types, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import hosted_pilot  # noqa: E402

POSIX = os.name == "posix" and hasattr(os, "fchown")


def folder_stat_says(folder, gid):
    """A replacement for os.stat that reports GID for FOLDER and the real answer for any other path."""
    real, want = os.stat, os.path.abspath(folder)

    def fake(path, *args, **kwargs):
        if isinstance(path, (str, bytes, os.PathLike)) and os.path.abspath(os.fsdecode(path)) == want:
            return types.SimpleNamespace(st_gid=gid, st_mode=real(path, *args, **kwargs).st_mode)
        return real(path, *args, **kwargs)
    return fake


class WithoutPrivilege(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.path = os.path.join(self.folder, "state.json")
        self.gid = os.stat(self.folder).st_gid if os.name == "posix" else 0  # the group a new file gets here
        self.other = max(self.gid, os.getegid() if os.name == "posix" else 0) + 1  # one that is neither

    def write(self, mode, folder_gid, fchown):
        with mock.patch("os.fchown", fchown, create=True), mock.patch("os.stat", folder_stat_says(self.folder, folder_gid)):
            hosted_pilot.atomic_write(self.path, b"{}", mode)

    @unittest.skipUnless(POSIX, "needs file groups")
    def test_a_file_in_another_group_than_its_folder_is_given_the_folders_group(self):
        calls = []
        self.write(0o640, self.other, lambda fd, uid, gid: calls.append((uid, gid)))
        self.assertEqual(calls, [(-1, self.other)])  # the group only: the owner is left as it is

    @unittest.skipUnless(POSIX, "needs file groups")
    def test_the_mode_is_set_after_the_group_and_is_never_wider_than_asked(self):
        order = []
        real_fchmod = os.fchmod
        with mock.patch("os.fchmod", lambda fd, m: (order.append("fchmod"), real_fchmod(fd, m))[1]):
            self.write(0o640, self.other, lambda fd, uid, gid: order.append("fchown"))
        self.assertEqual(order, ["fchown", "fchmod"])
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o640)

    @unittest.skipUnless(POSIX, "needs file groups")
    def test_a_file_already_in_its_folders_group_is_not_touched(self):
        calls = []
        self.write(0o640, self.gid, lambda fd, uid, gid: calls.append(gid))
        self.assertEqual(calls, [])

    @unittest.skipUnless(POSIX, "needs file groups")
    def test_a_file_nobody_else_may_read_is_not_given_a_group(self):
        calls = []
        self.write(0o600, self.other, lambda fd, uid, gid: calls.append(gid))
        self.write(None, self.other, lambda fd, uid, gid: calls.append(gid))
        self.assertEqual(calls, [])  # no group bits, so the group is of no use and is left alone

    @unittest.skipUnless(POSIX, "needs file groups")
    def test_a_refused_group_change_still_writes_the_file_with_the_asked_mode(self):
        def refused(fd, uid, gid):
            raise PermissionError(1, "Operation not permitted")
        self.write(0o640, self.other, refused)  # must not raise
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), b"{}")
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o640)
        self.assertEqual(os.listdir(self.folder), ["state.json"])  # and leaves no temporary file

    @unittest.skipUnless(POSIX, "needs file groups")
    def test_a_system_without_the_call_writes_the_file_as_before(self):
        def missing(fd, uid, gid):
            raise AttributeError("no fchown here")
        self.write(0o640, self.other, missing)
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), b"{}")


@unittest.skipUnless(POSIX, "needs file groups")
class WithAGroupOfTheRunningUser(unittest.TestCase):
    def other_group(self):
        """A group the running user may give files to, other than its own primary one; None when there is none (a user with no
        supplementary group, as in a bare test sandbox)."""
        for gid in os.getgroups():
            if gid != os.getegid():
                return gid
        return None

    def test_the_rewritten_file_has_the_group_of_a_folder_that_has_no_group_bit(self):
        gid = self.other_group()
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        path = os.path.join(folder, "hosted-revoked.json")
        if gid is not None:
            os.chown(folder, -1, gid)
        os.chmod(folder, 0o750)  # no group bit: a new file is not given the folder's group by the system
        self.assertFalse(os.stat(folder).st_mode & stat.S_ISGID)
        for _ in range(2):  # the first write and a rewrite, the way the portal rewrites the list on every deletion
            hosted_pilot.atomic_write(path, b'{"revoked": []}', 0o640)
            info = os.stat(path)
            self.assertEqual(info.st_gid, os.stat(folder).st_gid)
            self.assertEqual(stat.S_IMODE(info.st_mode), 0o640)
        # Without a second group there is nothing to change to: the file is in the folder's group already and this test has shown
        # only that the write still works. The test above, which needs no privilege, covers the call itself.
        if gid is not None:
            self.assertEqual(os.stat(path).st_gid, gid)
            self.assertNotEqual(os.stat(path).st_gid, os.getegid())


if __name__ == "__main__":
    unittest.main()
