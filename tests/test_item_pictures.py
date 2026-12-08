import hashlib, io, json, os, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [os.path.join(ROOT, "tools"), ROOT]

import item_pictures  # noqa: E402
sys.path[:0] = [HERE]
from tool_prerequisites import needs  # noqa: E402

try:
    from PIL import Image
except ImportError:  # building needs Pillow; the checks of the committed set and the raw-bytes checks below need none, and CI installs it (REQUIRE_TOOL_TESTS turns a missing one into a failure)
    Image = None

COMPARISONS = ("identical to the game picture", "differs from the game picture", "no game picture to compare with", "within 1 per channel of the game picture")


class CommittedSet(unittest.TestCase):
    def test_every_file_matches_the_manifest_and_nothing_else_is_there(self):
        self.assertEqual(item_pictures.verify(), [])

    def test_every_entry_says_where_it_came_from(self):
        with open(item_pictures.MANIFEST, encoding="utf-8") as f:
            manifest = json.load(f)
        self.assertGreater(len(manifest["items"]), 2000)
        self.assertEqual(manifest["artManifest"]["version"], 2)
        for key, entry in manifest["items"].items():
            self.assertEqual(key, key.lower())
            self.assertIn(entry["source"], item_pictures.COPIED)  # never a swatch tile, never a no-picture entry
            for name in ("sourceSha256", "sha256", "sourcePixelSha256"):
                self.assertEqual(len(entry[name]), 64, key)
            self.assertIn(entry["comparison"], COMPARISONS, key)
            # "identical" is said exactly where the game picture's pixel hash equals this picture's
            self.assertEqual(entry["comparison"] == COMPARISONS[0], entry["gamePixelSha256"] == entry["sourcePixelSha256"] != "", key)
            self.assertEqual(entry["comparison"] == COMPARISONS[2], entry["gamePixelSha256"] == "", key)
            self.assertEqual(entry["comparison"] == COMPARISONS[3], entry["maxChannelDelta"] == 1 and entry["gamePixelSha256"] not in ("", entry["sourcePixelSha256"]), key)
            self.assertIn("gameTexture", entry)
            self.assertTrue(entry["from"].startswith("console/web/public/images/items/"), key)
        self.assertEqual(manifest["leftOut"]["generatedSwatchTiles"], 112)

    def test_load_gives_a_file_for_each_lower_case_id(self):
        found = item_pictures.load()
        self.assertGreater(len(found), 2000)
        self.assertTrue(all(k == k.lower() and os.path.isfile(v) for k, v in found.items()))
        self.assertEqual(item_pictures.load(tempfile.gettempdir()), {})  # a folder with no manifest: no pictures, no error


class VerifyWithRawBytes(unittest.TestCase):
    """The committed-set check with stand-in bytes, so a verify() that stopped comparing hashes fails where Pillow is not installed."""

    def test_verify_finds_a_tampered_a_missing_a_stray_and_an_incomplete_entry(self):
        with tempfile.TemporaryDirectory() as folder:
            bodies = {"item_one": b"one bytes", "item_two": b"two bytes"}
            items = {}
            for key, body in bodies.items():
                with open(os.path.join(folder, key + ".webp"), "wb") as f:
                    f.write(body)
                items[key] = {"file": key + ".webp", "source": item_pictures.COPIED[0], "from": "console/web/public/images/items/%s.png" % key,
                              "sourceSha256": "1" * 64, "sourcePixelSha256": "2" * 64, "sha256": item_pictures.sha256(body)}

            def write_manifest():
                with open(os.path.join(folder, "manifest.json"), "w", encoding="utf-8") as f:
                    json.dump({"items": items}, f)
            write_manifest()
            self.assertEqual(item_pictures.verify(folder), [])
            with open(os.path.join(folder, "item_one.webp"), "wb") as f:  # the same size, other bytes
                f.write(b"one BYTES")
            self.assertEqual(item_pictures.verify(folder), ["item_one: file does not match its hash"])
            os.remove(os.path.join(folder, "item_two.webp"))
            with open(os.path.join(folder, "stray.webp"), "wb") as f:
                f.write(b"x")
            self.assertEqual(item_pictures.verify(folder), ["item_one: file does not match its hash", "item_two: file missing", "stray.webp: not in the manifest"])
            items["item_one"]["sha256"] = "short"
            write_manifest()
            self.assertIn("item_one: manifest entry incomplete", item_pictures.verify(folder))


def pixel_hash(image):
    return hashlib.sha256(image.width.to_bytes(4, "big") + image.height.to_bytes(4, "big") + image.convert("RGBA").tobytes()).hexdigest()


@needs(Image is not None, "Pillow is not installed")
class Build(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.src = os.path.join(self.work.name, "public")
        self.folder = os.path.join(self.src, "images", "items")
        os.makedirs(os.path.join(self.folder, "generic"))
        self.entries = {}

    def picture(self, item, source, relative, colour, game=None, **more):
        image = Image.new("RGBA", (256, 256), colour)
        path = os.path.join(self.src, *relative.split("/"))
        image.save(path)
        with open(path, "rb") as f:
            file_hash = hashlib.sha256(f.read()).hexdigest()
        entry = {"id": item, "source": source, "texture": "T_UI_Icon%s_D" % item, "file": relative, "pixel_sha256": pixel_hash(image), "file_sha256": file_hash, **more}
        if game is not None:
            entry["game_pixel_sha256"] = game
        self.entries[item] = entry
        return entry

    def write(self, attribution=True):
        with open(os.path.join(self.folder, "art-manifest.json"), "w", encoding="utf-8") as f:
            json.dump({"version": 2, "hash_definition": "x", "generated": "2026-12-03T00:00:00Z", "items": self.entries}, f)
        if attribution:
            with open(os.path.join(self.folder, "ATTRIBUTION.md"), "w", encoding="utf-8") as f:
                f.write("\n".join(["## Game Icons", "", "## Generated Swatch Tiles", "", "- `Item_Tile_Swatch.png`", ""]))
        return os.path.join(self.folder, "art-manifest.json")

    def test_build_copies_the_three_sources_checks_hashes_and_leaves_out_the_rest(self):
        one = self.picture("Item_One", "shipped", "images/items/Item_One.png", (200, 150, 40, 255))
        self.picture("Item_Game_Swatch", "shipped", "images/items/Item_Game_Swatch.png", (200, 150, 40, 255), game=one["pixel_sha256"])  # a swatch-named game icon stays
        self.picture("Item_Two", "extracted", "images/items/Item_Two.png", (10, 20, 30, 255), game=pixel_hash(Image.new("RGBA", (256, 256), (10, 20, 30, 255))))
        self.picture("Item_Near", "shipped", "images/items/Item_Near.png", (7, 7, 7, 255), game="1" * 64, max_delta=1)
        self.picture("Item_Gen", "generic-fallback", "images/items/generic/T_UI_IconGeneric_D.png", (90, 90, 90, 255))
        self.picture("Item_Off", "shipped", "images/items/Item_Off.png", (1, 2, 3, 255), game="0" * 64, max_delta=255, max_delta_shown=2, reason="reviewed deviation")
        self.entries["Item_Swatch2"] = {"id": "Item_Swatch2", "source": "generated-swatch", "file": "images/items/Item_Swatch2.png"}
        self.entries["Item_None"] = {"id": "Item_None", "source": "no-picture", "reason": "no icon"}
        art = self.write()
        out = os.path.join(self.work.name, "out")
        items, skipped = item_pictures.build(art, self.src, out)
        self.assertEqual(sorted(items), ["item_game_swatch", "item_gen", "item_near", "item_off", "item_one", "item_two"])
        self.assertEqual(sorted(skipped), ["Item_None", "Item_Swatch2"])
        self.assertIn("CC BY-NC-SA", skipped["Item_Swatch2"])
        with open(os.path.join(out, "manifest.json"), encoding="utf-8") as f:
            written = json.load(f)
        self.assertEqual((written["leftOut"]["generatedSwatchTiles"], written["leftOut"]["noPicture"]), (1, 1))
        self.assertEqual(items["item_one"]["source"], "shipped")
        self.assertEqual(items["item_one"]["from"], "console/web/public/images/items/Item_One.png")
        self.assertEqual(items["item_one"]["comparison"], "no game picture to compare with")
        self.assertEqual(items["item_two"]["comparison"], "identical to the game picture")
        self.assertEqual(items["item_gen"]["source"], "generic-fallback")
        self.assertEqual(items["item_near"]["comparison"], "within 1 per channel of the game picture")
        self.assertEqual((items["item_off"]["comparison"], items["item_off"]["maxChannelDelta"], items["item_off"]["maxChannelDeltaShown"]), ("differs from the game picture", 255, 2))
        self.assertEqual(items["item_off"]["reason"], "reviewed deviation")
        self.assertEqual(items["item_one"]["sourcePixelSha256"], items["item_game_swatch"]["sourcePixelSha256"])  # same pixels, same hash
        self.assertEqual(Image.open(os.path.join(out, "item_one.webp")).size, (item_pictures.SIZE, item_pictures.SIZE))
        self.assertEqual(item_pictures.verify(out), [])
        with open(os.path.join(out, "item_one.webp"), "ab") as f:
            f.write(b"x")
        self.assertEqual(item_pictures.verify(out), ["item_one: file does not match its hash"])
        open(os.path.join(out, "stray.webp"), "wb").close()
        self.assertIn("stray.webp: not in the manifest", item_pictures.verify(out))

    def test_a_file_that_does_not_match_its_hashes_stops_the_build(self):
        entry = self.picture("Item_One", "shipped", "images/items/Item_One.png", (200, 150, 40, 255))
        art = self.write()
        Image.new("RGBA", (256, 256), (9, 9, 9, 255)).save(os.path.join(self.src, "images", "items", "Item_One.png"))  # another picture under the same name
        with self.assertRaises(SystemExit) as stopped:
            item_pictures.build(art, self.src, os.path.join(self.work.name, "out"))
        self.assertIn("file hash", str(stopped.exception))
        entry["file_sha256"] = hashlib.sha256(open(os.path.join(self.src, "images", "items", "Item_One.png"), "rb").read()).hexdigest()
        art = self.write()  # the file hash now matches, the pixel hash does not
        with self.assertRaises(SystemExit) as stopped:
            item_pictures.build(art, self.src, os.path.join(self.work.name, "out"))
        self.assertIn("pixel hash", str(stopped.exception))

    def test_a_listed_swatch_tile_is_never_copied_whatever_the_manifest_says(self):
        self.picture("Item_Tile", "shipped", "images/items/Item_Tile_Swatch.png", (5, 5, 5, 255))
        art = self.write()
        with self.assertRaises(SystemExit) as stopped:
            item_pictures.build(art, self.src, os.path.join(self.work.name, "out"))
        self.assertIn("CC BY-NC-SA", str(stopped.exception))

    def test_an_unlisted_attribution_file_or_a_path_that_leaves_the_folder_stops_the_build(self):
        self.picture("Item_One", "shipped", "images/items/Item_One.png", (200, 150, 40, 255))
        art = self.write(attribution=False)
        with self.assertRaises(SystemExit):
            item_pictures.build(art, self.src, os.path.join(self.work.name, "out"))
        self.entries["Item_One"]["file"] = "../outside.png"
        art = self.write()
        with self.assertRaises(SystemExit) as stopped:
            item_pictures.build(art, self.src, os.path.join(self.work.name, "out"))
        self.assertIn("relative", str(stopped.exception))


if __name__ == "__main__":
    unittest.main()
