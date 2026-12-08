import json, os, re, shutil, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import portal_pictures  # noqa: E402
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
from tool_prerequisites import needs  # noqa: E402

try:
    import PIL  # noqa: F401
except ImportError:  # building and measuring need Pillow; CI installs it (REQUIRE_TOOL_TESTS turns a missing one into a failure), and the raw-bytes checks below run without it
    PIL = None


class PortalPictures(unittest.TestCase):
    def test_the_shipped_pictures_match_their_manifest(self):
        self.assertEqual(portal_pictures.verify(), [])

    def test_verify_finds_a_tampered_a_missing_and_a_stray_picture_with_no_picture_library(self):
        """Raw bytes stand in for the pictures, so this runs where Pillow is not installed: a verify() that stopped comparing hashes would fail here."""
        with tempfile.TemporaryDirectory() as out:
            os.makedirs(os.path.join(out, "specialization"))
            bodies = {"specialization/alpha.png": b"alpha bytes", "specialization/beta.png": b"beta bytes"}
            for name, body in bodies.items():
                with open(os.path.join(out, *name.split("/")), "wb") as f:
                    f.write(body)
            entry = {"key": "K", "from": "console/web/public/images/x.png", "sourceSha256": "1" * 64, "sourcePixelSha256": "2" * 64}
            pictures = {name: dict(entry, sha256=portal_pictures.sha256(body)) for name, body in bodies.items()}
            with open(os.path.join(out, "manifest.json"), "w", encoding="utf-8") as f:
                json.dump({"pictures": pictures}, f)
            self.assertEqual(portal_pictures.verify(out), [])
            with open(os.path.join(out, "specialization", "alpha.png"), "wb") as f:  # the same size, other bytes
                f.write(b"alpha BYTES")
            self.assertEqual(portal_pictures.verify(out), ["specialization/alpha.png: file does not match its hash"])
            os.remove(os.path.join(out, "specialization", "beta.png"))
            with open(os.path.join(out, "specialization", "stray.png"), "wb") as f:
                f.write(b"x")
            self.assertEqual(portal_pictures.verify(out), ["specialization/alpha.png: file does not match its hash", "specialization/beta.png: file missing",
                                                           "specialization/stray.png: not in the manifest"])
            pictures["specialization/alpha.png"]["sha256"] = ""
            with open(os.path.join(out, "manifest.json"), "w", encoding="utf-8") as f:
                json.dump({"pictures": pictures}, f)
            self.assertIn("specialization/alpha.png: manifest entry incomplete", portal_pictures.verify(out))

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
        with open(os.path.join(ROOT, "portal", "js", "art.js"), encoding="utf-8") as f:
            text = f.read()
        listed = set(re.findall(r'"(\w+\.png)"', text))
        on_disk = {n for d in os.listdir(portal_pictures.IMG) if os.path.isdir(os.path.join(portal_pictures.IMG, d)) for n in os.listdir(os.path.join(portal_pictures.IMG, d))}
        self.assertEqual(listed, on_disk)

    @needs(PIL is not None, "Pillow is not installed")
    def test_build_copies_by_key_hashes_and_measures_against_the_extracted_texture(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            src, cmp_, out = (os.path.join(tmp, d) for d in ("src", "cmp", "out"))
            for d in (os.path.join(src, "specialization"), cmp_):
                os.makedirs(d)
            Image.new("RGBA", (4, 4), (10, 20, 30, 255)).save(os.path.join(src, "specialization", "a.png"))
            Image.new("RGBA", (4, 4), (10, 20, 33, 255)).save(os.path.join(cmp_, "T_A.png"))
            keys = os.path.join(tmp, "keys.json")
            json.dump({"Alpha": {"texture": "T_A", "file": "specialization/a.png", "source": "map"},
                       "Beta Two_x": {"texture": "T_NONE", "file": "specialization/a.png", "source": "map"}}, open(keys, "w"))
            portal_pictures.build("specialization", keys, src, cmp_, out)
            m = json.load(open(os.path.join(out, "manifest.json")))["pictures"]
            self.assertEqual(sorted(m), ["specialization/alpha.png", "specialization/betatwox.png"])
            self.assertEqual((m["specialization/alpha.png"]["comparison"], m["specialization/alpha.png"]["maxChannelDelta"]), ("differs", 3))
            self.assertIsNone(m["specialization/betatwox.png"]["maxChannelDelta"])
            self.assertEqual(portal_pictures.verify(out), [])
            open(os.path.join(out, "specialization", "stray.png"), "wb").write(b"x")
            self.assertIn("specialization/stray.png: not in the manifest", portal_pictures.verify(out))
            with open(os.path.join(out, "specialization", "alpha.png"), "ab") as f:
                f.write(b"x")
            self.assertTrue(any("does not match its hash" in p for p in portal_pictures.verify(out)))

    @needs(PIL is not None, "Pillow is not installed")
    def test_a_larger_extracted_texture_is_measured_after_scaling_down_and_never_called_identical(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            image = Image.new("RGBA", (4, 4), (10, 20, 30, 255))
            Image.new("RGBA", (8, 8), (10, 20, 30, 255)).save(os.path.join(tmp, "T_B.png"))
            found = portal_pictures.compare(image, "T_B", tmp)
            self.assertIn("size differs", found["comparison"])
            self.assertIsNone(found["maxChannelDelta"])
            self.assertEqual(found["maxChannelDeltaScaled"], 0)

    def test_a_prefix_can_be_stripped_from_the_file_name_only(self):
        self.assertEqual(portal_pictures.file_name("DA_HouseAlexin", "DA_House"), "alexin")
        self.assertEqual(portal_pictures.file_name("SpecialVendorActive_Armor"), "specialvendoractivearmor")
        self.assertEqual(portal_pictures.file_name("Alexin", "DA_House"), "alexin")  # a key without the prefix is left alone
        self.assertEqual(portal_pictures.check_keys({"DA_HouseAlexin": {"file": "a.png"}}, "DA_House"), {"DA_HouseAlexin": "alexin"})
        with self.assertRaises(SystemExit):  # two keys that differ only in the stripped prefix collide
            portal_pictures.check_keys({"DA_HouseAlexin": {"file": "a.png"}, "Alexin": {"file": "b.png"}}, "DA_House")

    @needs(PIL is not None, "Pillow is not installed")
    def test_several_compare_folders_are_tried_in_order_and_a_texture_of_another_shape_gets_no_scaled_figure(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            one, two = os.path.join(tmp, "one"), os.path.join(tmp, "two")
            os.makedirs(one)
            os.makedirs(two)
            image = Image.new("RGBA", (8, 4), (10, 20, 30, 255))
            Image.new("RGBA", (8, 4), (10, 20, 30, 255)).save(os.path.join(two, "T_C.png"))
            found = portal_pictures.compare(image, "T_C", [one, two])
            self.assertEqual((found["comparison"], found["maxChannelDelta"]), ("identical", 0))
            self.assertTrue(found["comparedWith"].endswith("two"))
            self.assertEqual(portal_pictures.compare(image, "T_NONE", [one, two])["comparison"], "no extracted texture to compare with")
            Image.new("RGBA", (16, 16), (10, 20, 30, 255)).save(os.path.join(one, "T_D.png"))  # square against a 2:1 picture
            found = portal_pictures.compare(image, "T_D", [one, two])
            self.assertIn("size differs", found["comparison"])
            self.assertNotIn("maxChannelDeltaScaled", found)

    def test_two_keys_with_one_file_name_and_a_picture_path_outside_the_source_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            keys = os.path.join(tmp, "k.json")
            json.dump({"Scout Ornithopter": {"texture": "", "file": "a.png"}, "scout_ornithopter": {"texture": "", "file": "a.png"}}, open(keys, "w"))
            with self.assertRaises(SystemExit):
                portal_pictures.build("vehicle", keys, tmp, None, os.path.join(tmp, "out"))
            json.dump({"Out": {"texture": "", "file": "../a.png"}}, open(keys, "w"))
            with self.assertRaises(SystemExit):
                portal_pictures.build("vehicle", keys, tmp, None, os.path.join(tmp, "out"))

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
