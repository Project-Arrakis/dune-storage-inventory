"""tools/check_state_backup.py and deploy/imperium/imperium-backup.sh: a copy of the state files is kept only when the
server's own reader accepts it, and old copies expire."""
import json, os, re, shutil, subprocess, sys, tempfile, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import check_state_backup  # noqa: E402

GOOD_STATE = {"revoked": ["0" * 32 + ".json"]}
GOOD_LINKS = {"links": [{"steam_id": "7656" + "1190000000001", "dataset": "1" * 32 + ".json", "note": "Player A"}]}


def write(folder, state=GOOD_STATE, links=GOOD_LINKS):
    if state is not None:
        with open(os.path.join(folder, "hosted-revoked.json"), "w", encoding="utf-8") as f:
            f.write(state if isinstance(state, str) else json.dumps(state))
    if links is not None:
        with open(os.path.join(folder, "hosted-links.json"), "w", encoding="utf-8") as f:
            f.write(links if isinstance(links, str) else json.dumps(links))


class Checker(unittest.TestCase):
    def folder(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        return d

    def test_a_good_copy_passes(self):
        d = self.folder()
        write(d)
        self.assertIsNone(check_state_backup.check(d))

    def test_a_good_copy_with_a_pepper_and_tombstones_passes(self):
        d = self.folder()
        write(d, {"revoked": [], "pepper": "a" * 64, "tombstones": ["b" * 64]})
        self.assertIsNone(check_state_backup.check(d))

    def test_every_way_a_state_file_could_merely_look_empty_is_refused(self):
        for bad in ({}, {"revoked": "none"}, {"revoked": [], "extra": 1}, {"revoked": ["not-a-token"]},
                    {"revoked": [], "tombstones": ["b" * 64]}, {"revoked": [], "pepper": "short"}, "[]", "{ not json", ""):
            d = self.folder()
            write(d, bad)
            self.assertIsNotNone(check_state_backup.check(d), bad)

    def test_a_missing_file_or_a_bad_link_table_is_refused(self):
        d = self.folder()
        write(d, links=None)
        self.assertEqual(check_state_backup.check(d), "link table missing")
        d = self.folder()
        write(d, state=None)
        self.assertEqual(check_state_backup.check(d), "state file missing")
        for bad in ({}, {"links": "x"}, {"links": [1]}, "[]", "{ no"):
            d = self.folder()
            write(d, links=bad)
            self.assertIsNotNone(check_state_backup.check(d), bad)

    def test_the_message_never_holds_a_value_or_a_path(self):
        d = self.folder()
        write(d, {"revoked": ["secret-looking-value"]})
        out = subprocess.run([sys.executable, "-I", "-B", os.path.join(ROOT, "tools", "check_state_backup.py"), d],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 1)
        self.assertNotIn("secret-looking-value", out.stdout + out.stderr)
        self.assertNotIn(d, out.stdout + out.stderr)

    def test_the_command_exits_zero_on_a_good_copy_and_two_on_wrong_use(self):
        d = self.folder()
        write(d)
        tool = os.path.join(ROOT, "tools", "check_state_backup.py")
        self.assertEqual(subprocess.run([sys.executable, "-I", "-B", tool, d], capture_output=True).returncode, 0)
        self.assertEqual(subprocess.run([sys.executable, "-I", "-B", tool], capture_output=True).returncode, 2)


@unittest.skipUnless(shutil.which("sh") and shutil.which("sha256sum") and shutil.which("mktemp"), "needs a POSIX shell with coreutils")
class BackupScript(unittest.TestCase):
    SCRIPT = os.path.join(ROOT, "deploy", "imperium", "imperium-backup.sh")

    def setUp(self):
        self.work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.work, True)
        self.src, self.dst = os.path.join(self.work, "var"), os.path.join(self.work, "backups")
        os.mkdir(self.src)
        write(self.src)

    def run_script(self, **env):
        e = dict(os.environ, IMPERIUM_STATE_DIR=self.src, IMPERIUM_BACKUP_DIR=self.dst, IMPERIUM_APP_DIR=ROOT,
                 IMPERIUM_KEEP_DAYS="30", IMPERIUM_PYTHON=sys.executable, **env)
        return subprocess.run(["sh", self.SCRIPT], env=e, capture_output=True, text=True)

    def copies(self):
        return sorted(n for n in os.listdir(self.dst) if n.startswith("20")) if os.path.isdir(self.dst) else []

    def test_a_good_state_makes_one_checked_copy_with_hashes_and_no_leftovers(self):
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        (name,) = self.copies()
        self.assertEqual(sorted(os.listdir(os.path.join(self.dst, name))), ["SHA256SUMS", "hosted-links.json", "hosted-revoked.json"])
        self.assertEqual([n for n in os.listdir(self.dst) if n.startswith(".tmp")], [])

    def test_a_state_the_server_would_refuse_is_never_kept(self):
        write(self.src, state={"revoked": [], "extra": 1})
        r = self.run_script()
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.copies(), [])
        self.assertEqual([n for n in os.listdir(self.dst) if n.startswith(".tmp")], [])

    def test_copies_older_than_the_window_are_removed_and_newer_ones_stay(self):
        os.makedirs(os.path.join(self.dst, "20200101T000000Z"))
        os.makedirs(os.path.join(self.dst, "20990101T000000Z"))
        old = os.path.join(self.dst, "20200101T000000Z")
        long_ago = 946684800  # year 2000
        os.utime(old, (long_ago, long_ago))
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        names = self.copies()
        self.assertNotIn("20200101T000000Z", names)
        self.assertIn("20990101T000000Z", names)
        self.assertEqual(len(names), 2)

    def test_the_files_are_found_in_the_collector_layout_too_and_an_explicit_path_wins(self):
        os.makedirs(os.path.join(self.src, "state"))
        os.makedirs(os.path.join(self.src, "links"))
        write(os.path.join(self.src, "state"), state={"revoked": ["2" * 32 + ".json"]}, links=None)
        write(os.path.join(self.src, "links"), state=None, links=GOOD_LINKS)
        os.remove(os.path.join(self.src, "hosted-revoked.json"))
        os.remove(os.path.join(self.src, "hosted-links.json"))
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        (name,) = self.copies()
        with open(os.path.join(self.dst, name, "hosted-revoked.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"revoked": ["2" * 32 + ".json"]})
        other = os.path.join(self.work, "elsewhere.json")
        with open(other, "w", encoding="utf-8") as f:
            json.dump({"revoked": ["3" * 32 + ".json"]}, f)
        time.sleep(1.1)  # the copies are named by the second
        r = self.run_script(IMPERIUM_STATE_FILE=other)
        self.assertEqual(r.returncode, 0, r.stderr)
        newest = self.copies()[-1]
        with open(os.path.join(self.dst, newest, "hosted-revoked.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"revoked": ["3" * 32 + ".json"]})

    def age(self, name, days):
        path = os.path.join(self.dst, name)
        stamp = time.time() - days * 86400
        os.utime(path, (stamp, stamp))

    def test_a_copy_is_gone_before_the_stated_window_ends_and_a_younger_one_stays(self):
        for name, days in (("20260101T000000Z", 29), ("20260102T000000Z", 27), ("20260103T000000Z", 5)):
            os.makedirs(os.path.join(self.dst, name))
            self.age(name, days)
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        names = self.copies()
        self.assertNotIn("20260101T000000Z", names)  # 29 days old: gone (30 days is the promise)
        self.assertIn("20260102T000000Z", names)
        self.assertIn("20260103T000000Z", names)

    def test_old_copies_are_pruned_even_when_the_new_copy_fails(self):
        os.makedirs(os.path.join(self.dst, "20260101T000000Z"))
        self.age("20260101T000000Z", 40)
        write(self.src, state={"revoked": [], "extra": 1})  # the server would refuse this one
        r = self.run_script()
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("20260101T000000Z", self.copies())

    def run_script_with_limit(self, seconds=30, **env):
        """Like run_script, but a run that waits (a pipe where a file should be) is ended after SECONDS and reported as a timeout."""
        e = dict(os.environ, IMPERIUM_STATE_DIR=self.src, IMPERIUM_BACKUP_DIR=self.dst, IMPERIUM_APP_DIR=ROOT,
                 IMPERIUM_KEEP_DAYS="30", IMPERIUM_PYTHON=sys.executable, **env)
        out = os.path.join(self.work, "run.out")
        with open(out, "wb") as sink:  # a file, not a pipe: a child left behind cannot hold a reader of ours
            proc = subprocess.Popen(["sh", self.SCRIPT], env=e, stdout=sink, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                    start_new_session=True)
            try:
                code = proc.wait(timeout=seconds)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, 9)
                proc.wait()
                return None, "timeout"
        with open(out, encoding="utf-8", errors="replace") as f:
            return code, f.read()

    @unittest.skipUnless(hasattr(os, "symlink") and os.name == "posix", "needs links")
    def test_a_link_in_the_place_of_a_state_file_is_refused_and_nothing_is_kept(self):
        # a service user can put a link where the table is (the folder is group-writable): the old copy followed it and kept what it pointed at
        elsewhere = os.path.join(self.work, "elsewhere-links.json")
        os.replace(os.path.join(self.src, "hosted-links.json"), elsewhere)
        os.symlink(elsewhere, os.path.join(self.src, "hosted-links.json"))
        code, out = self.run_script_with_limit()
        self.assertEqual(code, 1, out)
        self.assertIn("not a plain file", out)
        self.assertEqual(self.copies(), [])
        self.assertEqual([n for n in os.listdir(self.dst) if n.startswith(".tmp")], [])
        # the same for the file an explicit setting names
        other = os.path.join(self.work, "state-link.json")
        os.symlink(os.path.join(self.src, "hosted-revoked.json"), other)
        os.remove(os.path.join(self.src, "hosted-links.json"))
        os.replace(elsewhere, os.path.join(self.src, "hosted-links.json"))
        code, out = self.run_script_with_limit(IMPERIUM_STATE_FILE=other)
        self.assertEqual(code, 1, out)
        self.assertEqual(self.copies(), [])

    @unittest.skipUnless(hasattr(os, "mkfifo") and os.name == "posix", "needs pipes")
    def test_a_pipe_in_the_place_of_a_state_file_ends_the_run_at_once_instead_of_waiting(self):
        os.remove(os.path.join(self.src, "hosted-revoked.json"))
        os.mkfifo(os.path.join(self.src, "hosted-revoked.json"))
        code, out = self.run_script_with_limit(seconds=20)
        self.assertIsNotNone(code, "the copy waited for a pipe")
        self.assertEqual(code, 1, out)
        self.assertEqual(self.copies(), [])
        self.assertEqual([n for n in os.listdir(self.dst) if n.startswith(".tmp")], [])

    def test_the_kept_files_are_plain_files_and_no_owner_is_copied(self):
        with open(self.SCRIPT, encoding="utf-8") as f:
            script = f.read()
        code = "\n".join(l for l in script.splitlines() if not l.lstrip().startswith("#"))
        copies = re.findall(r"\bcp\b[^\n]*", code)  # exactly one copy command: the times only, no owner (a capability) and no mode
        self.assertEqual(len(copies), 1, copies)
        self.assertTrue(copies[0].startswith('cp -P --preserve=timestamps -- "$1" '), copies[0])  # -P: never follows a link
        self.assertIn('[ -L "$1" ]', code)
        self.assertIn('[ ! -f "$1" ]', code)
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        (name,) = self.copies()
        for n in ("hosted-revoked.json", "hosted-links.json"):
            self.assertTrue(os.path.isfile(os.path.join(self.dst, name, n)))
            self.assertFalse(os.path.islink(os.path.join(self.dst, name, n)))

    def test_a_working_folder_left_by_a_killed_run_is_removed_after_a_day(self):
        os.makedirs(os.path.join(self.dst, ".tmp.old"))
        os.makedirs(os.path.join(self.dst, ".tmp.new"))
        self.age(".tmp.old", 2)
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        left = os.listdir(self.dst)
        self.assertNotIn(".tmp.old", left)
        self.assertIn(".tmp.new", left)


if __name__ == "__main__":
    unittest.main()
