import csv, io, json, os, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [os.path.join(ROOT, "tools"), ROOT]

import item_pictures  # noqa: E402

try:
    from PIL import Image
except ImportError:  # building is a maintainer's job; the check of the committed set below needs no Pillow
    Image = None

TSV_COLUMNS = ["template_id", "name", "best_source", "console_picture", "extracted_picture", "c_texture", "c_texture_shared_by_items", "reason"]


class CommittedSet(unittest.TestCase):
    def test_every_file_matches_the_manifest_and_nothing_else_is_there(self):
        self.assertEqual(item_pictures.verify(), [])

    def test_every_entry_says_where_it_came_from(self):
        with open(item_pictures.MANIFEST, encoding="utf-8") as f:
            manifest = json.load(f)
        self.assertGreater(len(manifest["items"]), 2000)
        for key, entry in manifest["items"].items():
            self.assertEqual(key, key.lower())
            self.assertIn(entry["source"], ("B", "C"))
            self.assertEqual(len(entry["sourceSha256"]), 64)
            self.assertEqual(len(entry["sha256"]), 64)
            self.assertEqual(len(entry["sourcePixelSha256"]), 64)
            self.assertIn(entry["comparison"].split(" (")[0], ("identical", "within 1 per channel", "differs", "size differs", "is the texture", "no extracted texture to compare with"), key)
            self.assertEqual(entry["maxChannelDelta"] is None, entry["comparison"].startswith(("size differs", "no extracted")), key)  # a delta is there exactly when it was measured
            self.assertIn("gameTexture", entry)  # the game's icon texture for the item (empty for the few the audit could not name)
            self.assertTrue(entry["from"].startswith("console/web/public/images/items/") if entry["source"] == "B" else entry["from"].startswith("T_UI_"), key)

    def test_load_gives_a_file_for_each_lower_case_id(self):
        found = item_pictures.load()
        self.assertGreater(len(found), 2000)
        self.assertTrue(all(k == k.lower() and os.path.isfile(v) for k, v in found.items()))
        self.assertEqual(item_pictures.load(tempfile.gettempdir()), {})  # a folder with no manifest: no pictures, no error


@unittest.skipIf(Image is None, "Pillow is not installed")
class Build(unittest.TestCase):
    def test_build_shrinks_skips_generic_and_missing_and_records_hashes(self):
        with tempfile.TemporaryDirectory() as work:
            b_dir, c_dir, out = (os.path.join(work, n) for n in ("b", "c", "out"))
            os.makedirs(b_dir), os.makedirs(c_dir)
            for folder, name in ((b_dir, "Item_One.png"), (b_dir, "Item_Tile_Swatch.png"), (b_dir, "Item_Game_Swatch.png"), (c_dir, "T_UI_IconTwo_D.png"), (c_dir, "T_UI_IconGeneric_D.png")):
                Image.new("RGBA", (256, 256), (200, 150, 40, 255)).save(os.path.join(folder, name))
            with open(os.path.join(b_dir, "ATTRIBUTION.md"), "w", encoding="utf-8") as f:
                f.write("\n".join(["## Game Icons", "", "- `Item_Game_Swatch.png` is not in the list below", "", "## Generated Swatch Tiles", "",
                                   "The license applies to:", "", "- `Item_Tile_Swatch.png`", ""]))
            rows = [["Item_Tile_Swatch", "Tile", "B", "console/web/public/images/items/Item_Tile_Swatch.png", "", "", "0", ""],
                    ["Item_Game_Swatch", "Game", "B", "console/web/public/images/items/Item_Game_Swatch.png", "", "", "0", ""],
                    ["Item_One", "One", "B", "console/web/public/images/items/Item_One.png", "", "", "0", ""],
                    ["Item_Two", "Two", "C", "", "C:/x/png/T_UI_IconTwo_D.png", "T_UI_IconTwo_D", "3", ""],
                    ["Item_Gen", "Generic", "C", "", "C:/x/png/T_UI_IconGeneric_D.png", "T_UI_IconGeneric_D", "196", ""],
                    ["Item_Gone", "Gone", "B", "console/web/public/images/items/Item_Gone.png", "", "", "0", ""],
                    ["Item_None", "None", "none", "", "", "", "0", "no icon"]]
            tsv = os.path.join(work, "map.tsv")
            with open(tsv, "w", encoding="utf-8", newline="") as f:
                w = csv.writer(f, delimiter="\t")
                w.writerow(TSV_COLUMNS)
                w.writerows(rows)
            items, skipped = item_pictures.build(tsv, b_dir, c_dir, out)
            self.assertEqual(sorted(items), ["item_game_swatch", "item_one", "item_two"])  # a swatch-named game icon stays
            self.assertEqual(sorted(skipped), ["Item_Gen", "Item_Gone", "Item_None", "Item_Tile_Swatch"])  # the listed tile does not
            self.assertIn("CC BY-NC-SA", skipped["Item_Tile_Swatch"])
            with open(os.path.join(out, "manifest.json"), encoding="utf-8") as f:
                self.assertEqual(json.load(f)["leftOut"]["generatedSwatchTiles"], 1)
            self.assertEqual(items["item_one"]["source"], "B")
            self.assertEqual(items["item_two"]["from"], "T_UI_IconTwo_D")
            self.assertEqual(items["item_two"]["gameTexture"], "T_UI_IconTwo_D")
            self.assertEqual((items["item_two"]["comparison"], items["item_two"]["maxChannelDelta"]), ("is the texture", 0))
            self.assertEqual((items["item_one"]["comparison"], items["item_one"]["maxChannelDelta"]), ("no extracted texture to compare with", None))
            self.assertEqual(items["item_one"]["sourcePixelSha256"], items["item_game_swatch"]["sourcePixelSha256"])  # same pixels, same hash
            self.assertEqual(Image.open(os.path.join(out, "item_one.webp")).size, (item_pictures.SIZE, item_pictures.SIZE))
            self.assertEqual(item_pictures.verify(out), [])
            with open(os.path.join(out, "item_one.webp"), "ab") as f:
                f.write(b"x")
            self.assertEqual(item_pictures.verify(out), ["item_one: file does not match its hash"])
            open(os.path.join(out, "stray.webp"), "wb").close()
            self.assertIn("stray.webp: not in the manifest", item_pictures.verify(out))


if __name__ == "__main__":
    unittest.main()
