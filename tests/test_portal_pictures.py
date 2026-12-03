import json, os, re, shutil, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import portal_pictures  # noqa: E402

try:
    import PIL  # noqa: F401
except ImportError:  # building and measuring need Pillow, a maintainer's tool: CI does not install it, and everything else here runs without it
    PIL = None


class PortalPictures(unittest.TestCase):
    def test_the_shipped_pictures_match_their_manifest(self):
        self.assertEqual(portal_pictures.verify(), [])

    def test_every_manifest_entry_records_where_it_came_from_and_what_was_measured(self):
        pictures = json.load(open(os.path.join(portal_pictures.IMG, "manifest.json"), encoding="utf-8"))["pictures"]
        self.assertTrue(pictures)
        for name, e in pictures.items():
            self.assertRegex(name, r"^[a-z]+/[a-z0-9]+\.png$")
            for k in ("key", "from", "sourceSha256", "sourcePixelSha256", "sha256", "comparison"):
                self.assertTrue(e.get(k), (name, k))
            self.assertIn("maxChannelDelta", e)
            if e["maxChannelDelta"] is None:  # never claims a match that was not measured
                self.assertNotIn(e["comparison"], ("identical", "within 1 per channel"), name)

    def test_the_names_on_disk_are_the_ones_art_js_lists(self):
        text = open(os.path.join(ROOT, "portal", "js", "art.js"), encoding="utf-8").read()
        listed = set(re.findall(r'(\w+): "(\w+\.png)"', text))
        on_disk = {(os.path.splitext(n)[0], n) for n in os.listdir(os.path.join(portal_pictures.IMG, "specialization"))}
        self.assertEqual(listed, on_disk)

    @unittest.skipIf(PIL is None, "Pillow is not installed")
    def test_build_copies_by_key_hashes_and_measures_against_the_extracted_texture(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            src, cmp_, out = (os.path.join(tmp, d) for d in ("src", "cmp", "out"))
            for d in (src, cmp_):
                os.makedirs(d)
            Image.new("RGBA", (4, 4), (10, 20, 30, 255)).save(os.path.join(src, "a.png"))
            Image.new("RGBA", (4, 4), (10, 20, 33, 255)).save(os.path.join(cmp_, "T_A.png"))
            keys = os.path.join(tmp, "keys.json")
            json.dump({"Alpha": {"texture": "T_A", "file": "specialization/a.png", "source": "map"},
                       "Beta": {"texture": "T_NONE", "file": "specialization/a.png", "source": "map"}}, open(keys, "w"))
            portal_pictures.build("specialization", keys, src, cmp_, out)
            m = json.load(open(os.path.join(out, "manifest.json")))["pictures"]
            self.assertEqual(sorted(m), ["specialization/alpha.png", "specialization/beta.png"])
            self.assertEqual((m["specialization/alpha.png"]["comparison"], m["specialization/alpha.png"]["maxChannelDelta"]), ("differs", 3))
            self.assertIsNone(m["specialization/beta.png"]["maxChannelDelta"])
            self.assertEqual(portal_pictures.verify(out), [])
            open(os.path.join(out, "specialization", "stray.png"), "wb").write(b"x")
            self.assertIn("specialization/stray.png: not in the manifest", portal_pictures.verify(out))
            with open(os.path.join(out, "specialization", "alpha.png"), "ab") as f:
                f.write(b"x")
            self.assertTrue(any("does not match its hash" in p for p in portal_pictures.verify(out)))

    def test_a_key_that_cannot_be_a_safe_file_name_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            keys = os.path.join(tmp, "k.json")
            json.dump({"../x": {"texture": "", "file": "a.png"}}, open(keys, "w"))
            with self.assertRaises(SystemExit):
                portal_pictures.build("specialization", keys, tmp, None, os.path.join(tmp, "out"))
            with self.assertRaises(SystemExit):
                portal_pictures.build("Spec/../x", keys, tmp, None, os.path.join(tmp, "out"))


if __name__ == "__main__":
    unittest.main()
