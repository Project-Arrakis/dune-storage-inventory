import json, os, re, shutil, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import vendor_tau  # noqa: E402

REAL = os.path.join(ROOT, "portal", "vendor")


def run_git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.autocrlf=false", "-C", cwd] + list(args),
                   check=True, capture_output=True)


def head(cwd):
    return subprocess.run(["git", "-C", cwd, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()


def write(base, rel, data):
    path = os.path.join(base, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode())


MINI_CONFIG = {"trees": {
    "tau": {"folder": "internal/web/static", "rules": [
        {"action": "exclude", "prefix": "held/", "why": "held back"},
        {"action": "include", "prefix": "pics/"},
        {"action": "include", "dir": ""}]},
    "design": {"folder": "design", "rules": [
        {"action": "include", "prefix": "assets/"}, {"action": "include", "path": "VERSION"},
        {"action": "exclude", "glob": "*.go", "why": "go code"}]},
    "notices": {"files": [{"from": "LICENSE", "as": "tau-LICENSE"}, {"from": "docs/art-notice.md", "as": "tau-art-notice.md"}]}}}

NOTICE_WITH_SECTION = """# Notice
## Read-only hosted use (#1)
- `internal/web/static/pics/`: **Offered.** Shown to signed-in players.
- `internal/web/static/maps/`: **Offered for two pictures only:** `a.png` and `b.png`, shown in a peek. **Not offered until replaced:** `c.png`.
- `internal/web/static/held/`: **Not offered until confirmed.** Held back.
## Another section
"""


def make_editor_repo(tmp, notice="# Notice, no hosted-use section\n", extra_static=None, tag_ok=True):
    """A small editor repository: a page, a picture folder, a held-back folder, a design module with a tag."""
    repo = os.path.join(tmp, "editor")
    os.makedirs(repo)
    run_git(repo, "init", "-q")
    write(repo, "internal/web/static/app.js", "var a = 1;\r\nvar b = 2;\r\n")  # CRLF on purpose: bytes must survive untouched
    write(repo, "internal/web/static/index.html", "<script src=\"/app.js\"></script>\n")
    write(repo, "internal/web/static/pics/x.png", bytes(range(256)))
    write(repo, "internal/web/static/held/h.png", b"held")
    write(repo, "design/VERSION", "v0.0.1\n")
    write(repo, "design/assets/tokens.css", ":root{}\n")
    write(repo, "design/design.go", "package design\n")
    write(repo, "LICENSE", "MIT\n")
    write(repo, "docs/art-notice.md", notice)
    for rel, data in (extra_static or {}).items():
        write(repo, "internal/web/static/" + rel, data)
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "one")
    if tag_ok:
        run_git(repo, "tag", "design/v0.0.1")
    return repo


def make_vendor_dir(tmp, name="vendor"):
    d = os.path.join(tmp, name)
    os.makedirs(d)
    with open(os.path.join(d, "vendor.json"), "w") as f:
        json.dump(MINI_CONFIG, f)
    return d


class RealTree(unittest.TestCase):
    """The tree that is committed in this repository. One scratch copy is made for the tests that damage it; each test puts back what it touched."""

    TOUCHED = ("PIN", "MANIFEST.json", "tau/app.js", "tau/html.js", "design/assets/tokens.css")

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.copy = os.path.join(cls._tmp.name, "vendor")
        shutil.copytree(REAL, cls.copy)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def tearDown(self):
        for rel in self.TOUCHED:
            shutil.copyfile(os.path.join(REAL, *rel.split("/")), os.path.join(self.copy, *rel.split("/")))
        extra = os.path.join(self.copy, "tau", "extra.js")
        if os.path.exists(extra):
            os.remove(extra)

    def test_the_vendored_files_match_the_manifest(self):
        self.assertEqual(vendor_tau.check(), [])

    def test_the_scratch_copy_is_clean_before_the_damage(self):
        self.assertEqual(vendor_tau.check(self.copy), [])

    def test_a_planted_one_byte_edit_fails_the_check(self):
        target = os.path.join(self.copy, "tau", "app.js")
        with open(target, "rb") as f:
            body = bytearray(f.read())
        body[len(body) // 2] ^= 1  # one bit of one byte, same size
        with open(target, "wb") as f:
            f.write(body)
        problems = vendor_tau.check(self.copy)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("content differs: tau/app.js", problems[0])

    def test_one_added_byte_a_missing_file_and_an_extra_file_all_fail(self):
        with open(os.path.join(self.copy, "tau", "html.js"), "ab") as f:
            f.write(b" ")
        os.remove(os.path.join(self.copy, "design", "assets", "tokens.css"))
        write(self.copy, "tau/extra.js", "x")
        text = "\n".join(vendor_tau.check(self.copy))
        self.assertIn("size differs: tau/html.js", text)
        self.assertIn("missing: design/assets/tokens.css", text)
        self.assertIn("not in the manifest: tau/extra.js", text)

    def test_the_pin_moving_without_the_manifest_fails(self):
        with open(os.path.join(self.copy, "PIN"), "w") as f:
            f.write("0" * 40 + "\n")
        self.assertTrue(any("pin moved without a manifest update" in p for p in vendor_tau.check(self.copy)))

    def test_a_manifest_whose_totals_do_not_add_up_fails(self):
        path = os.path.join(self.copy, "MANIFEST.json")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        text = re.sub(r'("totals": \{"bytes": \d+, "files": )(\d+)', lambda m: m.group(1) + str(int(m.group(2)) + 1), text, count=1)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        self.assertTrue(any("totals" in p for p in vendor_tau.check(self.copy)))

    def test_every_script_and_style_the_page_loads_is_vendored(self):
        manifest = vendor_tau.load_manifest(REAL)
        have = {f["path"] for f in manifest["files"]}
        with open(os.path.join(REAL, "tau", "index.html"), encoding="utf-8") as f:
            page = f.read()
        refs = re.findall(r'(?:src|href)="(/[^"]+)"', page)
        self.assertGreater(len(refs), 20)
        for ref in refs:
            path = "design/assets/" + ref[len("/design/"):] if ref.startswith("/design/") else "tau" + ref
            self.assertIn(path, have, ref)

    def test_only_the_pictures_the_notice_offers_are_vendored_and_the_held_back_ones_are_not(self):
        manifest = vendor_tau.load_manifest(REAL)
        paths = {f["path"] for f in manifest["files"]}
        for held in ("tau/maps/hagga-basin.png", "tau/maps/deep-desert.png", "tau/maps/sink-basin.png"):
            self.assertNotIn(held, paths)
        self.assertEqual(sorted(p for p in paths if p.startswith("tau/maps/")), ["tau/maps/arrakeen.png", "tau/maps/harko-village.png"])
        for prefix in ("tau/maps/icons/", "tau/categories/", "tau/lcc/art/items/", "tau/lcc/art/standards/"):
            self.assertFalse([p for p in paths if p.startswith(prefix)], prefix)
        pics = [p for p in paths if p.lower().endswith(vendor_tau.PICTURE_EXT)]
        self.assertGreater(len(pics), 1000)
        for p in pics:
            self.assertTrue(p.startswith(("tau/item-pictures/", "tau/row-pictures/", "tau/skill-pictures/", "tau/research/", "tau/category-glyphs/",
                                          "tau/houses/", "tau/lcc/art/", "tau/maps/")), p)

    def test_the_pin_is_marked_while_it_is_a_placeholder(self):
        manifest = vendor_tau.load_manifest(REAL)
        if manifest["placeholder"]:
            self.assertIn("PLACEHOLDER", manifest["placeholderNote"])
        else:
            self.assertEqual(manifest["placeholderNote"], "")
            self.assertIn("notices/tau-art-notice.md", {f["path"] for f in manifest["files"]})

    def test_vendored_files_are_stored_as_they_are(self):
        with open(os.path.join(ROOT, ".gitattributes"), encoding="utf-8") as f:
            self.assertRegex(f.read(), r"(?m)^portal/vendor/\*\* -text")
        with open(os.path.join(REAL, "tau", "app.js"), "rb") as f:
            self.assertNotIn(b"\r\n", f.read(200000))  # the upstream blob is LF; a checkout that converted it would also fail the hash


class SmallEditor(unittest.TestCase):
    """The whole vendor and check cycle on a small editor repository made for the test."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.addCleanup(self._tmp.cleanup)

    def test_vendor_then_check_is_clean_and_keeps_the_bytes(self):
        repo = make_editor_repo(self.tmp)
        out = make_vendor_dir(self.tmp)
        m = vendor_tau.vendor(repo, head(repo), True, out)
        self.assertEqual(vendor_tau.check(out), [])
        with open(os.path.join(out, "tau", "app.js"), "rb") as f:
            self.assertEqual(f.read(), b"var a = 1;\r\nvar b = 2;\r\n")
        self.assertEqual(sorted(f["path"] for f in m["files"]),
                         ["design/VERSION", "design/assets/tokens.css", "notices/tau-LICENSE", "notices/tau-art-notice.md",
                          "tau/app.js", "tau/index.html", "tau/pics/x.png"])
        self.assertEqual([(e["tree"], e["files"]) for e in m["leftOut"]], [("design", 1), ("tau", 1)])
        with open(os.path.join(out, "PIN")) as f:
            self.assertEqual(f.read().strip(), head(repo))
        self.assertEqual(m["source"]["designTag"], "design/v0.0.1")

    def test_the_manifest_is_the_same_bytes_every_time(self):
        repo = make_editor_repo(self.tmp)
        out = make_vendor_dir(self.tmp)
        vendor_tau.vendor(repo, head(repo), False, out)
        first = vendor_tau.read_bytes(os.path.join(out, "MANIFEST.json"))
        vendor_tau.vendor(repo, head(repo), False, out)
        self.assertEqual(vendor_tau.read_bytes(os.path.join(out, "MANIFEST.json")), first)

    def test_a_file_no_rule_names_stops_the_run(self):
        repo = make_editor_repo(self.tmp, extra_static={"newdir/new.js": "x"})
        out = make_vendor_dir(self.tmp)
        with self.assertRaisesRegex(vendor_tau.Fail, "newdir/new.js"):
            vendor_tau.vendor(repo, head(repo), True, out)

    def test_a_design_folder_that_differs_from_its_tag_stops_the_run(self):
        repo = make_editor_repo(self.tmp)
        write(repo, "design/assets/tokens.css", ":root{color:red}\n")
        run_git(repo, "add", "-A")
        run_git(repo, "commit", "-q", "-m", "two")
        out = make_vendor_dir(self.tmp)
        with self.assertRaisesRegex(vendor_tau.Fail, "differs from the design tag"):
            vendor_tau.vendor(repo, head(repo), True, out)

    def test_a_missing_design_tag_stops_the_run(self):
        repo = make_editor_repo(self.tmp, tag_ok=False)
        out = make_vendor_dir(self.tmp)
        with self.assertRaisesRegex(vendor_tau.Fail, "does not exist"):
            vendor_tau.vendor(repo, head(repo), True, out)

    def test_a_short_or_unknown_pin_is_refused(self):
        repo = make_editor_repo(self.tmp)
        out = make_vendor_dir(self.tmp)
        with self.assertRaises(vendor_tau.Fail):
            vendor_tau.vendor(repo, head(repo)[:12], True, out)
        with self.assertRaises(vendor_tau.Fail):
            vendor_tau.vendor(repo, "1" * 40, True, out)

    def test_repinning_removes_files_that_left_the_editor(self):
        repo = make_editor_repo(self.tmp)
        out = make_vendor_dir(self.tmp)
        vendor_tau.vendor(repo, head(repo), True, out)
        run_git(repo, "rm", "-q", "internal/web/static/index.html")
        run_git(repo, "commit", "-q", "-m", "two")
        vendor_tau.vendor(repo, head(repo), True, out)
        self.assertFalse(os.path.exists(os.path.join(out, "tau", "index.html")))
        self.assertEqual(vendor_tau.check(out), [])

    def test_a_picture_is_vendored_only_where_the_copied_notice_offers_it(self):
        repo = make_editor_repo(self.tmp, notice=NOTICE_WITH_SECTION, extra_static={"maps/a.png": b"a", "maps/c.png": b"c", "other/o.png": b"o"})
        out = make_vendor_dir(self.tmp)
        with open(os.path.join(out, "vendor.json"), "w") as f:
            cfg = json.loads(json.dumps(MINI_CONFIG))
            cfg["trees"]["tau"]["rules"].insert(0, {"action": "include", "prefix": "maps/"})
            cfg["trees"]["tau"]["rules"].insert(0, {"action": "include", "prefix": "other/"})
            json.dump(cfg, f)
        vendor_tau.vendor(repo, head(repo), False, out)
        problems = vendor_tau.check(out)
        self.assertEqual(len(problems), 2, problems)
        self.assertTrue(any("tau/maps/c.png" in p for p in problems))  # named in the notice, but held back
        self.assertTrue(any("tau/other/o.png" in p for p in problems))  # no entry at all
        self.assertFalse(any("tau/maps/a.png" in p or "tau/pics/x.png" in p for p in problems))

    def test_without_the_hosted_use_section_only_a_placeholder_pin_passes(self):
        repo = make_editor_repo(self.tmp)
        out = make_vendor_dir(self.tmp)
        vendor_tau.vendor(repo, head(repo), False, out)
        self.assertTrue(any("no 'Read-only hosted use' section" in p for p in vendor_tau.check(out)))
        vendor_tau.vendor(repo, head(repo), True, out)
        self.assertEqual(vendor_tau.check(out), [])

    def test_a_vendored_edit_without_a_pin_move_fails_against_the_base_ref(self):
        repo = make_editor_repo(self.tmp)
        mine = os.path.join(self.tmp, "portal-repo")
        os.makedirs(mine)
        run_git(mine, "init", "-q", "-b", "main")
        out = os.path.join(mine, "portal", "vendor")
        os.makedirs(out)
        with open(os.path.join(out, "vendor.json"), "w") as f:
            json.dump(MINI_CONFIG, f)
        vendor_tau.vendor(repo, head(repo), True, out)
        run_git(mine, "add", "-A")
        run_git(mine, "commit", "-q", "-m", "vendor")
        run_git(mine, "checkout", "-q", "-b", "branch")
        # 1. a local edit, pin unchanged
        write(out, "tau/app.js", "var a = 2;\r\nvar b = 2;\r\n")
        run_git(mine, "add", "-A")
        run_git(mine, "commit", "-q", "-m", "edit")
        problems = vendor_tau.check(out, base="main", repo_root=mine)
        self.assertTrue(any("pin did not move" in p for p in problems), problems)
        # 2. the same change made upstream and vendored again: allowed
        write(repo, "internal/web/static/app.js", "var a = 2;\r\nvar b = 2;\r\n")
        run_git(repo, "add", "-A")
        run_git(repo, "commit", "-q", "-m", "two")
        vendor_tau.vendor(repo, head(repo), True, out)
        run_git(mine, "add", "-A")
        run_git(mine, "commit", "-q", "-m", "re-pin")
        self.assertEqual(vendor_tau.check(out, base="main", repo_root=mine), [])


if __name__ == "__main__":
    unittest.main()
