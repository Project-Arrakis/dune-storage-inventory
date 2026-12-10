"""Character appearance (tools/appearance.py and tools/appearance_ingest.py): the manifest, the gear read, the choice of picture, the answer and the
operator's ingest tool. The server's routes are in test_hosted_appearance.py. Every Steam-id-shaped marker is built from parts."""
import hashlib, io, json, os, shutil, struct, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import appearance, appearance_ingest  # noqa: E402
from tool_prerequisites import needs  # noqa: E402

try:
    from PIL import Image
except ImportError:  # the ingest tests need Pillow; CI installs it and REQUIRE_TOOL_TESTS turns a missing one into a failure
    Image = None

NOW = 1_800_000_000.0
T0 = appearance.iso(NOW - 3 * 86400)    # when the pictures were taken
T1 = appearance.iso(NOW - 600)          # the last successful gear read
T2 = appearance.iso(NOW - 300)          # the dataset's own time
BACKPACK_ONLY = "Backpack_Secret_Key_Item"
SCHEMATIC_ONLY = "Plan_Hidden_Unique_Schematic"
STEAM_SHAPED = "7656" + "1198000000042"
WORN = ["Light_Boots", "Light_Helmet", "Light_Top", "StillsuitBody"]


def fake_webp(seed=b"x"):
    body = b"WEBP" + b"VP8 " + struct.pack("<I", 8) + (seed * 8)[:8]
    return b"RIFF" + struct.pack("<I", len(body)) + body


def default_rows():
    return [
        {"item": "Light_Helmet", "kind": "Gear", "category": "Armor", "slot": 0, "name": "Hood of the Wanderer"},
        {"item": "Light_Top", "kind": "Gear", "category": "Armor", "slot": 1},
        {"item": "Light_Boots", "kind": "Gear", "category": "Armor", "slot": 4},
        {"item": "StillsuitBody", "kind": "Gear", "category": "Armor", "slot": 3},
        {"item": "Maula_Pistol", "kind": "Loadout", "category": "Weapons", "slot": 0, "name": "Maula Pistol"},
        {"item": "Sword_A", "kind": "Loadout", "category": "Weapons", "slot": 1},
        {"item": "Scanner_Tool", "kind": "Loadout", "category": "Tools", "slot": 2},
        {"item": BACKPACK_ONLY, "kind": "Backpack", "category": "Resources", "slot": 0, "stacks": 12},
        {"item": SCHEMATIC_ONLY, "kind": "Schematics", "slot": 0}]


def dataset(inventory_rows=None, observed=T2, gear_read=T1, with_inventory=True):
    player = {"overview": {"characterName": "CharAaa"}}
    if with_inventory:
        player["inventory"] = {"maxSlots": 40, "truncated": False, "observedAt": gear_read, "rows": inventory_rows if inventory_rows is not None else default_rows()}
    return {"observedAt": observed, "player": player}


def entry(n, view="avatar", variant="hooded", eyes="default", weapon=None, approved=True, depicts="same", captured=T0, seed=None):
    body = fake_webp(seed or bytes([n]))
    return {"n": n, "view": view, "variant": variant, "eyes": eyes, "weapon": weapon, "capturedAt": captured, "width": 512, "height": 512 if view == "avatar" else 900,
            "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest(), "approved": approved,
            "depicts": {"gear": list(WORN), "weapon": weapon} if depicts == "same" else depicts, "source": "capture"}


def manifest(*entries, **prefs):
    return appearance.validate_manifest({"schema": 1, "images": list(entries), "preferences": prefs})


class Manifest(unittest.TestCase):
    def test_a_good_manifest_is_kept(self):
        m = manifest(entry(1), entry(2, "card", "unhooded", "ibad"), variant="hooded", weapon="Sword_A")
        self.assertEqual([e["n"] for e in m["images"]], [1, 2])
        self.assertEqual(m["preferences"], {"variant": "hooded", "weapon": "Sword_A"})

    def test_unknown_keys_values_and_shapes_are_refused(self):
        bad = [lambda e: e.update(extra=1), lambda e: e.update(view="side"), lambda e: e.update(variant="masked"), lambda e: e.update(eyes="green"),
               lambda e: e.update(capturedAt="yesterday"), lambda e: e.update(capturedAt="2026-12-07T10:00:00"), lambda e: e.update(width=10),
               lambda e: e.update(bytes=appearance.MAX_IMAGE + 1), lambda e: e.update(sha256="abc"), lambda e: e.update(approved="yes"),
               lambda e: e.update(weapon="no spaces allowed"), lambda e: e.update(source="upload"), lambda e: e.update(n=0), lambda e: e.update(n=True),
               lambda e: e.update(depicts={"gear": ["a b"], "weapon": None}), lambda e: e.update(depicts={"gear": [], "weapon": None, "x": 1})]
        for change in bad:
            e = entry(1)
            change(e)
            self.assertEqual(manifest(e)["images"], [], change)

    def test_a_weapon_belongs_to_the_card_and_eyes_of_ibad_to_the_unhooded_view(self):
        self.assertEqual(manifest(entry(1, "avatar", weapon="Sword_A"))["images"], [])
        self.assertEqual(manifest(entry(1, "avatar", "hooded", "ibad"))["images"], [])      # the lenses stay: no Eyes of Ibad capture of the hooded view
        self.assertEqual(len(manifest(entry(1, "avatar", "unhooded", "ibad"))["images"]), 1)

    def test_two_approved_pictures_for_one_slot_make_the_file_unusable(self):
        self.assertIsNone(manifest(entry(1), entry(2)))
        self.assertIsNone(manifest(entry(1), entry(1, "card")))                              # one number twice
        self.assertIsNotNone(manifest(entry(1), entry(2, approved=False)))                   # a waiting picture beside the approved one is fine

    def test_wrong_schema_extra_top_level_keys_and_too_many_pictures(self):
        self.assertIsNone(appearance.validate_manifest({"schema": 2, "images": []}))
        self.assertIsNone(appearance.validate_manifest({"schema": 1, "images": [], "x": 1}))
        self.assertIsNone(appearance.validate_manifest({"schema": 1, "images": [entry(1)] * (appearance.MAX_IMAGES + 1)}))
        self.assertIsNone(appearance.validate_manifest([]))
        self.assertIsNone(appearance.validate_manifest({"schema": 1, "images": [], "preferences": {"colour": "red"}}))


class Gear(unittest.TestCase):
    def test_worn_and_hotbar_are_kept_and_backpack_and_schematics_are_dropped(self):
        g = appearance.gear_of(dataset())
        self.assertEqual([e["item"] for e in g["equipped"]], ["Light_Helmet", "Light_Top", "Light_Boots", "StillsuitBody"])
        self.assertEqual([e["slot"] for e in g["equipped"]], ["Helmet", "Top", "Boots", "Stillsuit"])
        self.assertEqual([w["item"] for w in g["weapons"]], ["Maula_Pistol", "Sword_A"])
        self.assertEqual([t["item"] for t in g["tools"]], ["Scanner_Tool"])
        text = json.dumps(g)
        self.assertNotIn(BACKPACK_ONLY, text)
        self.assertNotIn(SCHEMATIC_ONLY, text)

    def test_no_inventory_section_is_not_reported_not_empty(self):
        self.assertIsNone(appearance.gear_of(dataset(with_inventory=False)))
        self.assertIsNone(appearance.gear_of({}))
        self.assertIsNone(appearance.gear_of({"player": {"inventory": {"rows": "x"}}}))

    def test_a_row_with_a_bad_key_or_a_wrong_kind_is_ignored(self):
        g = appearance.gear_of(dataset([{"item": "has space", "kind": "Gear"}, {"kind": "Gear"}, {"item": "Ok_Item", "kind": "Other"}, {"item": "Worn_One", "kind": "Gear"}, "text", 5]))
        self.assertEqual([e["item"] for e in g["equipped"]], ["Worn_One"])
        self.assertEqual(g["equipped"][0]["slot"], "Worn item")

    def test_a_weapon_is_a_loadout_item_whose_category_says_weapon(self):
        g = appearance.gear_of(dataset([{"item": "Gun_One", "kind": "Loadout", "category": "Ranged Weapons"}, {"item": "Tool_One", "kind": "Loadout", "category": "Tools"},
                                        {"item": "NoCat", "kind": "Loadout"}]))
        self.assertEqual([w["item"] for w in g["weapons"]], ["Gun_One"])
        self.assertEqual([t["item"] for t in g["tools"]], ["NoCat", "Tool_One"])  # by hotbar position, then by key


class CutList(unittest.TestCase):
    """A gear list the Console cut (or that is longer than the tool reads) cannot prove that something is no longer worn."""
    def worn_rows(self):
        return [{"item": k, "kind": "Gear", "category": "Armor", "slot": i} for i, k in enumerate(WORN[:-1])]   # one depicted item (StillsuitBody) is missing from the list

    def test_a_complete_list_with_an_item_missing_says_it_is_no_longer_worn(self):
        m = manifest(entry(1))
        out = appearance.build(dataset(self.worn_rows()), m, NOW)
        self.assertEqual(out["images"][0]["state"], "out-of-date")
        self.assertEqual([r["item"] for r in out["images"][0]["removed"]], ["StillsuitBody"])

    def test_a_cut_list_never_says_an_item_is_no_longer_worn(self):
        data = dataset(self.worn_rows())
        data["player"]["inventory"]["truncated"] = True
        out = appearance.build(data, manifest(entry(1)), NOW)
        self.assertEqual((out["images"][0]["state"], out["images"][0]["removed"]), ("unknown", []))
        self.assertTrue(out["gear"]["truncated"])
        data["player"]["inventory"]["rows"].append({"item": "New_Cloak", "kind": "Gear", "category": "Armor", "slot": 9})   # an item that is there is really worn
        out = appearance.build(data, manifest(entry(1)), NOW)
        self.assertEqual((out["images"][0]["state"], [a["item"] for a in out["images"][0]["added"]], out["images"][0]["removed"]), ("out-of-date", ["New_Cloak"], []))

    def test_more_rows_than_the_tool_reads_count_as_a_cut_list(self):
        rows = self.worn_rows() + [{"item": "Pad_%d" % i, "kind": "Backpack"} for i in range(appearance.MAX_ROWS + 5)]
        out = appearance.build(dataset(rows), manifest(entry(1)), NOW)
        self.assertTrue(out["gear"]["truncated"])
        self.assertEqual(out["images"][0]["removed"], [])


class Pick(unittest.TestCase):
    """The same cases portal/tests/appearance.test.mjs runs against the page's copy of pick()."""
    def test_every_case_in_the_shared_fixture(self):
        with open(os.path.join(ROOT, "portal", "tests", "fixtures", "appearance-pick.json"), encoding="utf-8") as f:
            fx = json.load(f)
        self.assertGreaterEqual(len(fx["cases"]), 10)
        for c in fx["cases"]:
            pool = [i for i in fx["images"] if i["n"] not in c["without"]]
            got = appearance.pick(pool, c["view"], c["variant"], c["eyes"], c["weapon"])
            if c["expect"] is None:
                self.assertIsNone(got, c["name"])
            else:
                self.assertEqual({"n": got["image"]["n"], "eyesMatched": got["eyesMatched"], "weaponMatched": got["weaponMatched"]}, c["expect"], c["name"])


class Build(unittest.TestCase):
    def build(self, data=None, m=None, now=NOW, **kw):
        return appearance.build(data or dataset(), m, now, **kw)

    def test_no_capture_is_a_clean_empty_answer_with_the_gear(self):
        a = self.build()
        self.assertEqual(a["images"], [])
        self.assertEqual(a["variants"], {"avatar": [], "card": []})
        self.assertIsNone(a["defaults"]["variant"])
        self.assertEqual(len(a["gear"]["equipped"]), 4)

    def test_hooded_is_the_default_when_both_exist_and_only_approved_pictures_are_listed(self):
        m = manifest(entry(1, "avatar", "unhooded"), entry(2, "avatar", "hooded"), entry(3, "card", "hooded", approved=False))
        a = self.build(m=m)
        self.assertEqual(a["defaults"]["variant"], "hooded")
        self.assertEqual([i["src"] for i in a["images"]], ["appearance/i1.webp", "appearance/i2.webp"])
        self.assertEqual(a["variants"], {"avatar": ["hooded", "unhooded"], "card": []})

    def test_the_preference_wins_when_that_variant_has_a_picture_and_is_ignored_when_it_has_none(self):
        both = manifest(entry(1, "avatar", "unhooded"), entry(2, "avatar", "hooded"), variant="unhooded")
        self.assertEqual(self.build(m=both)["defaults"]["variant"], "unhooded")
        only_hooded = manifest(entry(2, "avatar", "hooded"), variant="unhooded")
        self.assertEqual(self.build(m=only_hooded)["defaults"]["variant"], "hooded")
        only_unhooded = manifest(entry(1, "avatar", "unhooded"))
        self.assertEqual(self.build(m=only_unhooded)["defaults"]["variant"], "unhooded")

    def test_eyes_of_ibad_is_a_portal_preference_never_a_verified_state(self):
        a = self.build(m=manifest(entry(1, "avatar", "unhooded"), entry(2, "avatar", "unhooded", "ibad"), eyes="ibad"))
        self.assertEqual(a["defaults"]["eyes"], "ibad")
        self.assertTrue(a["eyesOfIbad"]["pictureAvailable"])
        self.assertEqual(a["eyesOfIbad"]["source"], "preference")
        self.assertEqual(a["applied"]["eyesOfIbad"]["status"], "unknown")
        self.assertIn("preference", a["applied"]["eyesOfIbad"]["reason"])

    def test_applied_appearance_is_unknown_until_a_verified_source_says_so(self):
        a = self.build()
        for key in appearance.APPLIED:
            self.assertEqual(a["applied"][key]["status"], "unknown", key)
        b = self.build(verified={"helmetVisibility": "hidden"})
        self.assertEqual(b["applied"]["helmetVisibility"], {"status": "verified", "value": "hidden"})
        self.assertEqual(b["applied"]["transmog"]["status"], "unknown")

    def test_a_picture_is_current_when_the_worn_items_match_what_it_shows(self):
        a = self.build(m=manifest(entry(1)))
        self.assertEqual(a["images"][0]["state"], "current")

    def test_a_verified_change_of_worn_gear_makes_the_picture_out_of_date_and_names_the_change(self):
        changed = dataset([{"item": "Light_Helmet", "kind": "Gear", "category": "Armor", "slot": 0}, {"item": "Light_Top", "kind": "Gear", "slot": 1},
                           {"item": "Light_Boots", "kind": "Gear", "slot": 4}, {"item": "New_Cloak", "kind": "Gear", "slot": 5, "name": "Cloak of Dunes"}])
        i = self.build(changed, manifest(entry(1)))["images"][0]
        self.assertEqual(i["state"], "out-of-date")
        self.assertEqual(i["added"], [{"item": "New_Cloak", "name": "Cloak of Dunes"}])
        self.assertEqual(i["removed"], [{"item": "StillsuitBody"}])

    def test_a_backpack_change_never_makes_a_picture_out_of_date(self):
        moved = dataset()
        moved["player"]["inventory"]["rows"].append({"item": "Light_Gloves", "kind": "Backpack", "slot": 9})
        moved["player"]["inventory"]["rows"].append({"item": "Plan_New", "kind": "Schematics", "slot": 1})
        self.assertEqual(self.build(moved, manifest(entry(1)))["images"][0]["state"], "current")

    def test_a_picture_with_no_record_of_its_gear_or_no_gear_read_cannot_be_judged(self):
        self.assertEqual(self.build(m=manifest(entry(1, depicts=None)))["images"][0]["state"], "unknown")
        self.assertEqual(self.build(dataset(with_inventory=False), manifest(entry(1)))["images"][0]["state"], "unknown")

    def test_the_picture_time_and_the_gear_read_time_are_separate_and_the_age_is_the_reads(self):
        a = self.build(m=manifest(entry(1)))
        self.assertEqual(a["images"][0]["capturedAt"], T0)
        self.assertEqual(a["gear"]["observedAt"], T1)
        self.assertEqual(a["gear"]["ageSeconds"], 600)
        self.assertTrue(a["gear"]["readAtLatestUpdate"])

    def test_during_an_outage_the_last_known_gear_stays_with_its_age_and_the_latest_update_is_said_not_to_have_read_it(self):
        old = appearance.iso(NOW - 2 * 86400)
        a = self.build(dataset(gear_read=old, observed=T2), manifest(entry(1)))
        self.assertEqual(a["gear"]["ageSeconds"], 2 * 86400)
        self.assertFalse(a["gear"]["readAtLatestUpdate"])
        self.assertEqual(len(a["gear"]["equipped"]), 4)

    def test_a_gear_read_time_that_is_missing_is_not_reported_not_made_up(self):
        d = dataset()
        del d["player"]["inventory"]["observedAt"]
        a = self.build(d)
        self.assertIsNone(a["gear"]["observedAt"])
        self.assertIsNone(a["gear"]["ageSeconds"])
        self.assertIsNone(a["gear"]["readAtLatestUpdate"])

    def test_display_weapon_is_the_preference_when_it_is_in_the_hotbar_else_the_first_hotbar_weapon(self):
        self.assertEqual(self.build(m=manifest(entry(1), weapon="Sword_A"))["displayWeapon"], {"item": "Sword_A", "source": "preference"})
        self.assertEqual(self.build(m=manifest(entry(1), weapon="Left_Hotbar"))["displayWeapon"], {"item": "Maula_Pistol", "name": "Maula Pistol", "source": "default"})
        self.assertEqual(self.build()["displayWeapon"]["item"], "Maula_Pistol")
        self.assertIsNone(self.build(dataset([{"item": "Light_Top", "kind": "Gear"}]))["displayWeapon"])
        self.assertIsNone(self.build(dataset(with_inventory=False))["displayWeapon"])

    def test_switching_between_two_slotted_weapons_changes_the_choice_not_the_state_of_the_picture(self):
        for weapon in ("Maula_Pistol", "Sword_A"):
            a = self.build(m=manifest(entry(1), weapon=weapon))
            self.assertEqual(a["displayWeapon"]["item"], weapon)
            self.assertEqual(a["images"][0]["state"], "current")

    def test_a_hotbar_weapon_is_a_loadout_option_never_described_as_drawn(self):
        a = self.build()
        self.assertIn("does not say which one is drawn", a["weaponNote"])
        self.assertTrue(all("drawn" not in k.lower() for k in a["displayWeapon"]))
        self.assertTrue(all("drawn" not in k.lower() for w in a["gear"]["weapons"] for k in w))

    def test_an_armed_picture_whose_weapon_left_the_hotbar_is_flagged(self):
        d = dataset([{"item": "Light_Top", "kind": "Gear", "slot": 1}, {"item": "Maula_Pistol", "kind": "Loadout", "category": "Weapons", "slot": 0}])
        i = self.build(d, manifest(entry(1, "card", weapon="Sword_A", depicts={"gear": ["Light_Top"], "weapon": "Sword_A"})))["images"][0]
        self.assertIs(i["weaponInLoadout"], False)
        j = self.build(m=manifest(entry(1, "card", weapon="Sword_A")))["images"][0]
        self.assertIs(j["weaponInLoadout"], True)

    def test_the_answer_carries_no_backpack_schematic_account_or_row_field(self):
        d = dataset()
        d["player"]["inventory"]["rows"][0]["inventory_id"] = "NOT-COPIED"
        d["player"]["inventory"]["rows"][0]["note"] = STEAM_SHAPED
        text = json.dumps(self.build(d, manifest(entry(1), entry(2, "card"))))
        for needle in (BACKPACK_ONLY, SCHEMATIC_ONLY, "NOT-COPIED", STEAM_SHAPED, "stacks", "quality", "durability", "inventory", "steam", "maxVolume"):
            self.assertNotIn(needle.lower(), text.lower(), needle)

    def test_a_renderer_source_changes_nothing_but_the_source_word(self):
        e = entry(1)
        e["source"] = "renderer"
        a = self.build(m=manifest(e))
        self.assertEqual(a["source"], "renderer")
        self.assertEqual(a["images"][0]["state"], "current")


class Files(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.stem = "ab" * 16
        self.folder = os.path.join(self.root, self.stem)
        os.mkdir(self.folder)

    def put(self, e, body=None, name=None):
        with open(os.path.join(self.folder, name or "i%d.webp" % e["n"]), "wb") as f:
            f.write(body if body is not None else fake_webp(bytes([e["n"]])))

    def write_manifest(self, *entries):
        with open(os.path.join(self.folder, "manifest.json"), "w", encoding="utf-8") as f:
            json.dump({"schema": 1, "images": list(entries), "preferences": {}}, f)

    def test_an_approved_picture_is_read_when_size_header_and_hash_agree(self):
        e = entry(1)
        self.put(e)
        self.write_manifest(e)
        body, digest = appearance.read_image(self.root, self.stem, 1)
        self.assertEqual(digest, e["sha256"])
        self.assertTrue(body.startswith(b"RIFF"))

    def test_a_waiting_missing_swapped_or_wrongly_headed_picture_is_not_read(self):
        waiting = entry(1, approved=False)
        self.put(waiting)
        self.write_manifest(waiting)
        self.assertIsNone(appearance.read_image(self.root, self.stem, 1))
        e = entry(2)
        self.write_manifest(e)
        self.assertIsNone(appearance.read_image(self.root, self.stem, 2))                    # no file
        self.put(e, fake_webp(b"zzz"))                                                       # a different file of the same size
        self.assertIsNone(appearance.read_image(self.root, self.stem, 2))
        png = b"\x89PNG\r\n\x1a\n" + b"0" * (e["bytes"] - 8)
        self.put(e, png)
        self.assertIsNone(appearance.read_image(self.root, self.stem, 2))
        self.assertIsNone(appearance.read_image(self.root, self.stem, 9))

    def test_a_folder_name_must_be_a_dataset_token_stem(self):
        for bad in ("..", "../x", "AB" * 16, "ab" * 15, "ab" * 17, "a/b", "", None):
            self.assertIsNone(appearance.folder_of(self.root, bad), bad)
        self.assertEqual(appearance.stem_of("ab" * 16 + ".json"), "ab" * 16)
        self.assertIsNone(appearance.stem_of("ab" * 16 + ".json.bak"))

    def test_an_oversized_or_broken_manifest_is_no_manifest(self):
        with open(os.path.join(self.folder, "manifest.json"), "w") as f:
            f.write("x" * (appearance.MAX_MANIFEST + 1))
        self.assertIsNone(appearance.load_manifest(self.root, self.stem))
        with open(os.path.join(self.folder, "manifest.json"), "w") as f:
            f.write("{not json")
        self.assertIsNone(appearance.load_manifest(self.root, self.stem))

    @unittest.skipIf(os.name == "nt", "symbolic links need rights on Windows")
    def test_a_symbolic_link_is_not_followed(self):
        e = entry(1)
        self.write_manifest(e)
        outside = os.path.join(self.root, "outside.webp")
        with open(outside, "wb") as f:
            f.write(fake_webp(bytes([1])))
        os.symlink(outside, os.path.join(self.folder, "i1.webp"))
        self.assertIsNone(appearance.read_image(self.root, self.stem, 1))

    @unittest.skipIf(os.name == "nt", "symbolic links need rights on Windows")
    def test_a_players_folder_that_is_a_link_to_another_folder_is_not_followed(self):
        self.put(entry(1))
        other = os.path.join(self.root, "20" * 16)
        os.rename(self.folder, other)                                   # the real folder lives elsewhere ...
        os.symlink(other, self.folder)                                  # ... and the player's name is a link to it
        self.assertIsNone(appearance.load_manifest(self.root, self.stem))
        self.assertIsNone(appearance.read_image(self.root, self.stem, 1))

    @unittest.skipIf(os.name == "nt", "symbolic links need rights on Windows")
    def test_removing_a_captures_folder_that_is_a_link_removes_the_link_and_leaves_what_it_points_at(self):
        self.put(entry(1))
        other = os.path.join(self.root, "20" * 16)
        os.rename(self.folder, other)                                   # the real folder lives elsewhere (another player's, say) ...
        os.symlink(other, self.folder)                                  # ... and this player's name is a link to it
        self.assertTrue(appearance.remove_captures(self.root, self.stem))
        self.assertFalse(os.path.lexists(self.folder))                  # the link is gone: nothing is left under this player's name
        self.assertTrue(os.path.isfile(os.path.join(other, "manifest.json")))   # and what it pointed at was not followed or deleted
        self.assertTrue(appearance.remove_captures(self.root, self.stem))

    @unittest.skipIf(os.name == "nt", "symbolic links need rights on Windows")
    def test_removing_a_folder_with_a_link_inside_does_not_follow_the_link(self):
        self.put(entry(1))
        outside = os.path.join(self.root, "outside.webp")
        with open(outside, "wb") as f:
            f.write(fake_webp(bytes([1])))
        os.symlink(outside, os.path.join(self.folder, "i9.webp"))
        self.assertTrue(appearance.remove_captures(self.root, self.stem))
        self.assertFalse(os.path.lexists(self.folder))
        self.assertTrue(os.path.isfile(outside))

    def test_removing_a_players_captures_leaves_nothing_and_a_second_removal_is_fine(self):
        self.put(entry(1))
        self.assertTrue(appearance.remove_captures(self.root, self.stem))
        self.assertFalse(os.path.exists(self.folder))
        self.assertTrue(appearance.remove_captures(self.root, self.stem))


def source_png(path, size=(400, 600), colour=(120, 60, 30), exif=False, animated=False):
    image = Image.new("RGB", size, colour)
    if animated:
        image.save(path, "WEBP", save_all=True, append_images=[Image.new("RGB", size, (1, 2, 3))], duration=100)
        return
    kw = {}
    if exif:
        e = Image.Exif()
        e[0x010E] = "account name should not survive"
        kw["exif"] = e
    image.save(path, "PNG" if not exif else "JPEG", **kw)


@needs(Image is not None, "Pillow is not installed")
class Ingest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.caps = os.path.join(self.root, "caps")
        os.mkdir(self.caps)
        self.token = "cd" * 16 + ".json"
        self.folder = os.path.join(self.caps, "cd" * 16)

    def run_tool(self, *args):
        try:
            appearance_ingest.main(["--captures", self.caps, "--token", self.token, *args])
            return 0
        except SystemExit as e:
            return e.code or 0

    def src(self, name="s.png", **kw):
        path = os.path.join(self.root, name)
        source_png(path, **kw)
        return path

    def loaded(self):
        return appearance.load_manifest(self.caps, "cd" * 16)

    def test_add_crops_re_encodes_and_waits_for_approval(self):
        self.assertEqual(self.run_tool("add", "--source", self.src("s.jpg", exif=True), "--view", "avatar", "--variant", "hooded", "--crop", "50,20,300,300"), 0)
        m = self.loaded()
        self.assertEqual(len(m["images"]), 1)
        e = m["images"][0]
        self.assertFalse(e["approved"])
        self.assertEqual((e["width"], e["height"]), (300, 300))
        self.assertIsNone(appearance.read_image(self.caps, "cd" * 16, 1))                    # not shown before approval
        self.assertEqual(self.run_tool("approve", "1"), 0)
        body, _ = appearance.read_image(self.caps, "cd" * 16, 1)
        out = Image.open(io.BytesIO(body))
        self.assertEqual(out.format, "WEBP")
        self.assertEqual(out.size, (300, 300))
        self.assertNotIn(b"account name", body)
        self.assertFalse(out.info.get("exif"))

    def test_the_avatar_must_be_square_after_the_crop(self):
        self.assertNotEqual(self.run_tool("add", "--source", self.src(), "--view", "avatar", "--variant", "hooded", "--crop", "0,0,300,200"), 0)
        self.assertIsNone(self.loaded())

    def test_a_crop_outside_the_picture_a_text_file_an_animation_and_a_gif_are_refused(self):
        self.assertNotEqual(self.run_tool("add", "--source", self.src(), "--view", "card", "--variant", "hooded", "--crop", "0,0,900,900"), 0)
        notes = os.path.join(self.root, "notes.png")
        with open(notes, "wb") as f:
            f.write(b"this is not a picture")
        self.assertNotEqual(self.run_tool("add", "--source", notes, "--view", "card", "--variant", "hooded"), 0)
        self.assertNotEqual(self.run_tool("add", "--source", self.src("a.webp", animated=True), "--view", "card", "--variant", "hooded"), 0)
        gif = os.path.join(self.root, "g.gif")
        Image.new("RGB", (100, 100)).save(gif, "GIF")
        self.assertNotEqual(self.run_tool("add", "--source", gif, "--view", "card", "--variant", "hooded"), 0)
        self.assertIsNone(self.loaded())

    def test_redacted_areas_are_painted_out_before_the_crop(self):
        path = os.path.join(self.root, "r.png")
        Image.new("RGB", (400, 400), (250, 250, 250)).save(path)
        self.assertEqual(self.run_tool("add", "--source", path, "--view", "avatar", "--variant", "hooded", "--crop", "0,0,400,400", "--redact", "0,0,200,100"), 0)
        self.run_tool("approve", "1")
        body, _ = appearance.read_image(self.caps, "cd" * 16, 1)
        out = Image.open(io.BytesIO(body)).convert("RGB")
        self.assertLess(sum(out.getpixel((50, 50))), 200)          # painted dark
        self.assertGreater(sum(out.getpixel((300, 300))), 600)     # untouched

    def test_a_blended_redaction_takes_the_backdrop_colour_next_to_it_and_ignores_the_figure(self):
        path = os.path.join(self.root, "b.png")
        image = Image.new("RGB", (400, 400), (30, 34, 50))                      # a navy backdrop
        for x in range(0, 60):
            for y in range(150, 250):
                image.putpixel((x, y), (170, 130, 80))                          # a tan arm at the left edge, beside the area
        image.save(path)
        self.assertEqual(self.run_tool("add", "--source", path, "--view", "avatar", "--variant", "hooded", "--crop", "0,0,400,400",
                                       "--redact", "10,50,80,60", "--redact", "60,100,40,200", "--redact-blend"), 0)
        self.run_tool("approve", "1")
        body, _ = appearance.read_image(self.caps, "cd" * 16, 1)
        out = Image.open(io.BytesIO(body)).convert("RGB")
        r, g, b = out.getpixel((50, 80))
        self.assertTrue(abs(r - 30) < 8 and abs(g - 34) < 8 and abs(b - 50) < 8, (r, g, b))      # navy, not the dark neutral and not tan
        r, g, b = out.getpixel((80, 200))                                       # inside the second area, whose edge touches the tan arm: still navy
        self.assertTrue(abs(r - 30) < 8 and abs(b - 50) < 8, (r, g, b))

    def test_the_preview_site_holds_the_page_the_answer_and_only_the_approved_pictures(self):
        import appearance_preview
        self.assertEqual(self.run_tool("add", "--source", self.src(), "--view", "card", "--variant", "hooded"), 0)
        self.assertEqual(self.run_tool("add", "--source", self.src(), "--view", "card", "--variant", "unhooded"), 0)
        self.run_tool("approve", "1")                                            # picture 2 stays waiting
        out = os.path.join(self.root, "preview")
        self.assertEqual(appearance_preview.build_site(self.caps, "cd" * 16 + ".json", out, name="Preview Person"), 1)
        site = os.path.join(out, "portal")
        for name in ("index.html", "js/appearanceview.js", "css/appearance.css", "data/profile.json", "data/d1.json", "data/d1/appearance.json", "data/d1/appearance/i1.webp"):
            self.assertTrue(os.path.isfile(os.path.join(site, *name.split("/"))), name)
        self.assertFalse(os.path.exists(os.path.join(site, "data", "d1", "appearance", "i2.webp")))
        self.assertFalse(os.path.exists(os.path.join(site, "tests")))
        with open(os.path.join(site, "data", "d1", "appearance.json"), encoding="utf-8") as f:
            answer = json.load(f)
        self.assertEqual([i["src"] for i in answer["images"]], ["appearance/i1.webp"])
        with open(os.path.join(site, "data", "profile.json"), encoding="utf-8") as f:
            self.assertEqual([d["id"] for d in json.load(f)["datasets"]], ["d1"])
        with open(os.path.join(site, "data", "d1.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["player"]["overview"]["characterName"], "Preview Person")
        with self.assertRaises(SystemExit):
            appearance_preview.build_site(self.caps, "not-a-token.json", out)

    def test_a_manifest_that_would_silently_lose_an_entry_is_not_written(self):
        self.assertEqual(self.run_tool("add", "--source", self.src(), "--view", "card", "--variant", "hooded"), 0)
        raw = appearance_ingest.read_raw(appearance_ingest.folder_for(self.caps, "cd" * 16 + ".json"))
        raw["images"].append({"n": 2, "view": "side"})                                   # a bad entry: validate_manifest would drop it quietly
        with self.assertRaises(SystemExit):
            appearance_ingest.save_manifest(appearance_ingest.folder_for(self.caps, "cd" * 16 + ".json"), raw)

    def test_a_big_picture_is_scaled_to_the_limit(self):
        self.assertEqual(self.run_tool("add", "--source", self.src(size=(2400, 3600)), "--view", "card", "--variant", "unhooded", "--eyes", "ibad"), 0)
        e = self.loaded()["images"][0]
        self.assertEqual(max(e["width"], e["height"]), appearance_ingest.LIMITS["card"])
        self.assertEqual(e["eyes"], "ibad")

    def test_replacing_a_capture_keeps_the_old_one_until_the_new_one_is_approved_then_removes_it(self):
        for colour in ((10, 10, 10), (200, 200, 200)):
            self.assertEqual(self.run_tool("add", "--source", self.src(colour=colour), "--view", "card", "--variant", "hooded"), 0)
        self.assertEqual(self.run_tool("approve", "1"), 0)
        self.assertIsNotNone(appearance.read_image(self.caps, "cd" * 16, 1))
        self.assertIsNone(appearance.read_image(self.caps, "cd" * 16, 2))
        self.assertEqual(self.run_tool("approve", "2"), 0)
        self.assertIsNone(appearance.read_image(self.caps, "cd" * 16, 1))
        self.assertIsNotNone(appearance.read_image(self.caps, "cd" * 16, 2))
        self.assertFalse(os.path.exists(os.path.join(self.folder, "i1.webp")))
        self.assertEqual([e["n"] for e in self.loaded()["images"]], [2])

    def test_rules_of_the_view_are_checked_when_adding(self):
        s = self.src()
        self.assertNotEqual(self.run_tool("add", "--source", s, "--view", "avatar", "--variant", "unhooded", "--weapon", "Sword_A", "--crop", "0,0,300,300"), 0)
        self.assertNotEqual(self.run_tool("add", "--source", s, "--view", "card", "--variant", "hooded", "--eyes", "ibad"), 0)
        self.assertNotEqual(self.run_tool("add", "--source", s, "--view", "card", "--variant", "hooded", "--weapon", "not a key"), 0)
        self.assertNotEqual(self.run_tool("add", "--source", s, "--view", "card", "--variant", "hooded", "--captured-at", "last week"), 0)

    def test_the_token_must_be_a_dataset_file_name(self):
        for token in ("../x.json", "short.json", "CD" * 16 + ".json", ""):
            with self.assertRaises(SystemExit):
                appearance_ingest.main(["--captures", self.caps, "--token", token, "list"])

    def test_depicts_comes_from_the_datasets_last_gear_read_or_from_the_gear_option(self):
        ds = os.path.join(self.root, "datasets")
        os.mkdir(ds)
        with open(os.path.join(ds, self.token), "w", encoding="utf-8") as f:
            json.dump(dataset(), f)
        self.assertEqual(self.run_tool("add", "--source", self.src(), "--view", "card", "--variant", "hooded", "--depicts-from-dataset", ds), 0)
        self.assertEqual(self.loaded()["images"][0]["depicts"]["gear"], WORN)
        self.assertEqual(self.run_tool("add", "--source", self.src(), "--view", "card", "--variant", "unhooded", "--gear", "A_One,B_Two,A_One"), 0)
        self.assertEqual(self.loaded()["images"][1]["depicts"]["gear"], ["A_One", "B_Two"])
        self.assertNotEqual(self.run_tool("add", "--source", self.src(), "--view", "card", "--variant", "unhooded", "--eyes", "ibad", "--gear", "bad key"), 0)

    def test_preferences_are_set_and_cleared_and_validated(self):
        self.assertEqual(self.run_tool("prefer", "--variant", "unhooded", "--eyes", "ibad", "--weapon", "Sword_A"), 0)
        self.assertEqual(self.loaded()["preferences"], {"variant": "unhooded", "eyes": "ibad", "weapon": "Sword_A"})
        self.assertEqual(self.run_tool("prefer", "--weapon", "none"), 0)
        self.assertEqual(self.loaded()["preferences"], {"variant": "unhooded", "eyes": "ibad"})
        self.assertNotEqual(self.run_tool("prefer", "--weapon", "bad key"), 0)

    def test_remove_and_purge(self):
        self.run_tool("add", "--source", self.src(), "--view", "card", "--variant", "hooded")
        self.assertEqual(self.run_tool("remove", "1"), 0)
        self.assertEqual(self.loaded()["images"], [])
        self.assertNotEqual(self.run_tool("remove", "1"), 0)
        self.assertEqual(self.run_tool("purge"), 0)
        self.assertFalse(os.path.exists(self.folder))

    def test_a_damaged_manifest_is_left_alone(self):
        os.makedirs(self.folder)
        with open(os.path.join(self.folder, "manifest.json"), "w") as f:
            f.write("{broken")
        self.assertNotEqual(self.run_tool("add", "--source", self.src(), "--view", "card", "--variant", "hooded"), 0)
        with open(os.path.join(self.folder, "manifest.json")) as f:
            self.assertEqual(f.read(), "{broken")


if __name__ == "__main__":
    unittest.main()
