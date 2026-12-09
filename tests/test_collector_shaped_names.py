"""A name shaped like a platform id must drop one field, not stop the whole dataset (issue 238).

The hosted build's last check (build_hosted.forbidden_keys) refuses a dataset that holds any text shaped like a 17-digit platform id, and it
stays as it is. The console's own free-text names (a guild, a base, a container) used to reach it unchecked, so one such name made the
collector set the player aside for an hour ("Unusable") instead of building the dataset without that one name. These tests run the real
collector against the stand-in console, with one such name planted at a time, and look at the finished file.
Every planted id is built from parts so that no public-safety scan reads it as real.
"""
import json, os, sys, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import build_hosted, console_api, fake_console  # noqa: E402
from test_hosted_collector import SID_A, Rig, base_row, tab, vehicle_row  # noqa: E402

SHAPED = "7656119" + "0123456789"  # a platform id's shape (made up)


def digits_in(base):
    """SHAPED with each digit written in another script (the zero of that script is `base`)."""
    return "".join(chr(base + int(c)) for c in SHAPED)


def circled_negative(digit):
    """A dingbat digit (U+2776 to U+277E for 1 to 9, U+24FF for 0): a digit that has no compatibility form, so NFKC leaves it as it is."""
    return chr(0x2776 + digit - 1) if digit else chr(0x24FF)


# The same made-up id written to look like something else (issue 359), every one built from parts: other digits, a separator between the
# digits, a zero-width or other format character inside the run, and a mix. Each is an id to a reader and must be dropped like the plain one.
LOOKALIKES = {
    "full-width digits": digits_in(0xFF10),
    "Arabic-Indic digits": digits_in(0x0660),
    "Extended Arabic-Indic digits": digits_in(0x06F0),
    "Devanagari digits": digits_in(0x0966),
    "mathematical bold digits": digits_in(0x1D7CE),
    "a space inside": SHAPED[:7] + " " + SHAPED[7:],
    "a dash inside": SHAPED[:7] + "-" + SHAPED[7:],
    "a dot inside": SHAPED[:7] + "." + SHAPED[7:],
    "an underscore inside": SHAPED[:7] + "_" + SHAPED[7:],
    "a no-break space inside": SHAPED[:7] + chr(0xA0) + SHAPED[7:],
    "an en dash inside": SHAPED[:7] + chr(0x2013) + SHAPED[7:],
    "several separators inside": SHAPED[:3] + " - " + SHAPED[3:6] + "._" + SHAPED[6:9] + "  " + SHAPED[9:],
    "a space between every digit": " ".join(SHAPED),
    "a zero-width space inside": SHAPED[:7] + chr(0x200B) + SHAPED[7:],
    "a zero-width joiner between every digit": chr(0x200D).join(SHAPED),
    "a byte order mark inside": SHAPED[:9] + chr(0xFEFF) + SHAPED[9:],
    "a soft hyphen inside": SHAPED[:5] + chr(0xAD) + SHAPED[5:],
    "full-width digits and a dash": digits_in(0xFF10)[:7] + "-" + digits_in(0xFF10)[7:],
    "a mix of scripts and a space": digits_in(0x0660)[:5] + SHAPED[5:12] + " " + digits_in(0xFF10)[12:],
    "dingbat digits": "".join(circled_negative(int(c)) for c in SHAPED),
    "a circled number for two digits, 16 characters": SHAPED[:4] + chr(0x246A) + SHAPED[6:],  # NFKC makes it 17 digits
    "a comma inside": SHAPED[:7] + "," + SHAPED[7:],
    "a slash inside": SHAPED[:7] + "/" + SHAPED[7:],
    "an apostrophe inside": SHAPED[:7] + "'" + SHAPED[7:],
    "a colon inside": SHAPED[:7] + ":" + SHAPED[7:],
    "a Hangul filler inside": SHAPED[:7] + chr(0x3164) + SHAPED[7:],
    "a combining accent after a digit": SHAPED[:7] + chr(0x0301) + SHAPED[7:],
    "a variation selector after a digit": SHAPED[:7] + chr(0xFE0F) + SHAPED[7:],
    "a combining keycap after a digit": SHAPED[:7] + chr(0x20E3) + SHAPED[7:],
    "a combining grapheme joiner inside": SHAPED[:7] + chr(0x034F) + SHAPED[7:],
    "a control character inside": SHAPED[:7] + chr(1) + SHAPED[7:],
    "a tab inside": SHAPED[:7] + chr(9) + SHAPED[7:],
    "a symbol inside": SHAPED[:7] + chr(0x2022) + SHAPED[7:],
}
# texts that are not an id and must stay as they are: too few digits, another start, digits apart by a word, ordinary numbers
KEPT = ("Camp 12 - 34", "Base 2026-12-08", "555 123 4567", "7656118" + "-0123456789", "7656119" + " 012345678", SHAPED[:16],
        SHAPED[:7] + " north " + SHAPED[7:], "Level 7 - 6 - 5 - 6 - 1 - 1 - 9", "".join(chr(0xFF10 + int(c)) for c in SHAPED[:16]))


class ShapedNames(unittest.TestCase):
    def built(self, plant):
        """One player's dataset (as text) from a collector whose console has one name planted by plant(rig). Fails when it is not built."""
        rig = Rig(self)
        plant(rig)
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual((counts["built"], counts["dropped"]), (1, 0), rig.logbuf.getvalue())
        self.assertNotIn("unbuildable", rig.logbuf.getvalue())
        (row,) = rig.rows()
        with open(os.path.join(rig.datasets, row["dataset"]), encoding="utf-8") as f:
            text = f.read()
        data = json.loads(text)
        self.assertEqual(build_hosted.forbidden_keys(data), [])  # the last check, applied again to the file
        self.assertNotIn(SHAPED, text)
        return data, rig

    def test_a_guild_name_shaped_like_a_platform_id_is_dropped_and_the_rest_is_built(self):
        def plant(rig):
            rig.fake.actor_tabs["101"] = tab("101", "Aaa", [base_row(5, "BaseAaa")], [vehicle_row("VehAaa")], guild=SHAPED)
            guilds = [{"guild_id": "79", "guild_name": SHAPED, "member_count": 2}]
            patch = mock.patch.object(fake_console, "GUILDS", guilds)
            patch.start()
            self.addCleanup(patch.stop)
        data, rig = self.built(plant)
        self.assertNotIn("guild", data["player"])
        self.assertNotIn("guild", data["player"].get("overview", {}))
        self.assertEqual([b["name"] for b in data["player"]["bases"]], ["BaseAaa"])  # nothing else was lost
        self.assertEqual([v["name"] for v in data["player"]["vehicles"]], ["VehAaa"])
        self.assertEqual(data["player"]["overview"]["characterName"], "Aaa")
        self.assertEqual(data["player"]["storage"]["bases"][0]["name"], "BaseAaa")
        self.assertFalse([p for m, p in rig.fake.requests if p.startswith("/api/guilds")])  # a dropped name is not searched for either

    def test_a_base_name_shaped_like_a_platform_id_is_dropped_from_the_bases_tab(self):
        def plant(rig):
            rig.fake.actor_tabs["101"] = tab("101", "Aaa", [base_row(5, "Camp " + SHAPED)], [vehicle_row("VehAaa")], guild="Example Guild")
        data, _ = self.built(plant)
        (base,) = data["player"]["bases"]
        self.assertEqual(base["name"], "Unnamed base 1")  # a dropped name is numbered, never left empty (issue 304)
        self.assertEqual(base["type"], "Fief")  # the rest of the row stays
        self.assertEqual(data["player"]["guild"]["name"], "Example Guild")

    def test_a_base_name_shaped_like_a_platform_id_is_dropped_from_the_storage_view(self):
        def plant(rig):
            rig.fake.bases[0]["name"] = "Camp " + SHAPED
        data, _ = self.built(plant)
        (base,) = data["player"]["storage"]["bases"]
        self.assertEqual(base["name"], "Unnamed base 1")
        self.assertEqual([c["name"] for c in base["containers"]], ["BoxAaa"])  # its containers and their items stay
        self.assertEqual(base["containers"][0]["items"][0]["item"], "OilAaa")
        self.assertEqual([b["name"] for b in data["player"]["bases"]], ["BaseAaa"])

    def test_a_container_name_shaped_like_a_platform_id_falls_back_to_its_kind_and_keeps_its_items(self):
        def plant(rig):
            fake_console.BOXES[5][0]["name"] = "Crate " + SHAPED
        data, _ = self.built(plant)
        (box,) = data["player"]["storage"]["bases"][0]["containers"]
        self.assertEqual(box["name"], "Medium Storage")
        self.assertEqual(box["type"], "Medium Storage")
        self.assertEqual([i["item"] for i in box["items"]], ["OilAaa"])

    def test_every_name_at_once_still_builds_a_dataset(self):
        def plant(rig):
            rig.fake.actor_tabs["101"] = tab("101", "Aaa", [base_row(5, "Camp " + SHAPED)], [vehicle_row("VehAaa")], guild=SHAPED)
            rig.fake.bases[0]["name"] = "Camp " + SHAPED
            fake_console.BOXES[5][0]["name"] = "Crate " + SHAPED
        data, _ = self.built(plant)
        self.assertEqual(data["player"]["storage"]["bases"][0]["containers"][0]["items"][0]["quantity"], 12)

    def test_the_other_free_text_the_console_sends_is_dropped_the_same_way(self):
        """One planted at a time: a vehicle's name and type, a base's type and map, the character's name, its faction and the map of its
        profile, and the server's own title. Each stops the dataset without the cleaner; with it only that one field goes."""
        def vehicle(**changes):
            row = vehicle_row("Hopper")
            row.update(changes)
            return lambda rig: rig.fake.actor_tabs.update({"101": tab("101", "Aaa", [base_row(5, "BaseAaa")], [row])})

        def base(**changes):
            row = base_row(5, "BaseAaa")
            row.update(changes)
            return lambda rig: rig.fake.actor_tabs.update({"101": tab("101", "Aaa", [row], [vehicle_row("VehAaa")])})

        def profile(**changes):
            def plant(rig):
                found = tab("101", "Aaa", [base_row(5, "BaseAaa")], [vehicle_row("VehAaa")])
                found[""]["player"].update(changes)
                rig.fake.actor_tabs["101"] = found
            return plant

        def renamed(rig):  # the console's list, the profile and the base's owner all say the same name
            rig.fake.players[0] = ("101", "Aaa " + SHAPED)
            rig.fake.actor_tabs["101"] = tab("101", "Aaa " + SHAPED, [base_row(5, "BaseAaa")], [vehicle_row("VehAaa")])
            rig.fake.bases[0]["owner_name"] = "Aaa " + SHAPED

        def titled(rig):
            rig.fake.title = "Server " + SHAPED

        cases = (("vehicle name", vehicle(name="Hopper " + SHAPED)), ("vehicle type", vehicle(type="Type " + SHAPED)),
                 ("base type", base(base_type="Type " + SHAPED)), ("base map", base(map="Map" + SHAPED)),
                 ("character name", renamed), ("faction", profile(faction="House " + SHAPED)), ("profile map", profile(map="Map" + SHAPED)),
                 ("server title", titled))
        for what, plant in cases:
            with self.subTest(what):
                data, _ = self.built(plant)
                self.assertEqual(data["player"]["storage"]["bases"][0]["containers"][0]["items"][0]["item"], "OilAaa")  # the rest is there

    def two_bases(self, rig, name5, name6, **row):
        """The character owns two bases (5 in Sietch 1, 6 in Sietch 2), on the tab and in the storage view, with a box in each."""
        second = dict(base_row(6, name6), partition_id=2, **row)
        first = dict(base_row(5, name5), **row)
        rig.fake.actor_tabs["101"] = tab("101", "Aaa", [first, second], [vehicle_row("VehAaa")], guild="Example Guild")
        rig.fake.bases[0]["name"] = name5
        rig.fake.bases.append({"base_id": 6, "name": name6, "map": "HaggaBasin", "owner_name": "Aaa", "partition_id": 2,
                               "partitionMap": "Survival_1"})
        rig.fake.rosters[6] = [("101", 1)]
        for target, new in ((fake_console.BOXES, {6: [{"placeableId": "987610", "name": "BoxCcc", "typeName": "Medium Storage",
                                                       "items": [{"templateId": "OilCcc", "quantity": 3}]}]}),
                            (fake_console.SLOTS, {"987610": [{"templateId": "OilCcc", "quantity": 3, "qualityLevel": 0}]})):
            patch = mock.patch.dict(target, new)
            patch.start()
            self.addCleanup(patch.stop)

    def table(self, first, second):
        patch = mock.patch.object(fake_console, "TABLE", "DIMENSION  DISPLAY NAME    PASSWORD\n0          %s  (unset)\n1          %s  (set)\n" % (first, second))
        patch.start()
        self.addCleanup(patch.stop)

    def test_two_bases_with_names_shaped_like_a_platform_id_each_lose_only_the_name(self):
        data, _ = self.built(lambda rig: self.two_bases(rig, "Camp " + SHAPED, SHAPED + " Camp"))
        self.assertEqual(len(data["player"]["bases"]), 2)
        for base in data["player"]["bases"]:
            self.assertEqual(base["type"], "Fief")
        # each dropped name is a distinct numbered one, the same on the Bases tab and in the storage view, so the page pairs them exactly (issue 304)
        self.assertEqual([b["name"] for b in data["player"]["bases"]], ["Unnamed base 1", "Unnamed base 2"])
        stored = data["player"]["storage"]["bases"]
        self.assertEqual([b["name"] for b in stored], ["Unnamed base 1", "Unnamed base 2"])
        self.assertEqual([c["name"] for b in stored for c in b["containers"]], ["BoxAaa", "BoxCcc"])  # the boxes and their items stay
        self.assertEqual([c["items"][0]["item"] for b in stored for c in b["containers"]], ["OilAaa", "OilCcc"])

    def test_two_bases_whose_names_were_dropped_pair_with_their_own_boxes_in_whatever_order_the_tabs_list_them(self):
        """Issue 304: the page pairs the Bases tab with the storage view by name. Two dropped names used to be two empty names, which pair by
        position; the tab and the storage view can list bases in a different order, so the boxes could show under the other base."""
        def plant(rig):
            self.two_bases(rig, "Camp " + SHAPED, "Other " + SHAPED)
            rig.fake.actor_tabs["101"]["bases"]["rows"].reverse()  # the tab lists base 6 first, the storage view base 5 first
        data, _ = self.built(plant)
        tab_names = [b["name"] for b in data["player"]["bases"]]
        self.assertEqual(sorted(tab_names), ["Unnamed base 1", "Unnamed base 2"])
        self.assertEqual(tab_names, ["Unnamed base 2", "Unnamed base 1"])  # the tab's own order is kept
        by_name = {b["name"]: [c["name"] for c in b["containers"]] for b in data["player"]["storage"]["bases"]}
        self.assertEqual(by_name, {"Unnamed base 1": ["BoxAaa"], "Unnamed base 2": ["BoxCcc"]})  # base 5's box under base 5's number, 6's under 6's

    def test_a_dropped_name_never_takes_a_number_a_real_name_already_says(self):
        """A base really called "Unnamed base 1" and a base whose name was dropped must not both be "Unnamed base 1": the page pairs the
        first match by name."""
        def plant(rig):
            self.two_bases(rig, "Unnamed base 1", "Camp " + SHAPED)
        data, _ = self.built(plant)
        self.assertEqual([b["name"] for b in data["player"]["bases"]], ["Unnamed base 1", "Unnamed base 2"])
        self.assertEqual([b["name"] for b in data["player"]["storage"]["bases"]], ["Unnamed base 1", "Unnamed base 2"])

    def test_a_base_missing_from_one_list_does_not_shift_the_numbers_of_the_others(self):
        """Issue 304: the Bases tab and the storage view are read separately and can list different bases. One base has one number on both,
        so the page never pairs it with the containers of another."""
        def tab_lacks_the_first(rig):
            self.two_bases(rig, "Camp " + SHAPED, "Other " + SHAPED)
            del rig.fake.actor_tabs["101"]["bases"]["rows"][0]  # the tab lists base 6 only; the storage view lists 5 and 6

        def storage_lacks_the_first(rig):
            self.two_bases(rig, "Camp " + SHAPED, "Other " + SHAPED)
            rig.fake.rosters[5] = [("102", 1)]  # base 5 is no longer this character's in the storage view; the tab still lists both

        # (the plant, the tab's names, the storage view's boxes by base name): base 6 holds BoxCcc and has the same name on both lists
        for what, plant, shown, stored in (
                ("the tab lacks base 5", tab_lacks_the_first, ["Unnamed base 2"], {"Unnamed base 1": ["BoxAaa"], "Unnamed base 2": ["BoxCcc"]}),
                ("the storage view lacks base 5", storage_lacks_the_first, ["Unnamed base 2", "Unnamed base 1"], {"Unnamed base 1": ["BoxCcc"]})):
            with self.subTest(what):
                data, _ = self.built(plant)
                self.assertEqual([b["name"] for b in data["player"]["bases"]], shown)
                self.assertEqual({b["name"]: [c["name"] for c in b["containers"]] for b in data["player"]["storage"]["bases"]}, stored)

    def test_the_numbers_are_kept_per_player_not_per_character_name(self):
        """Two players can have one character name in one pass: their bases are numbered on their own."""
        class Reader:
            pass

        reader = Reader()
        nameless = lambda base_id: {"base_id": base_id, "name": SHAPED}
        first = console_api._unnamed_numbers(reader, console_api._numbering_key(101, "Same"), [nameless(5), nameless(9)])
        second = console_api._unnamed_numbers(reader, console_api._numbering_key(102, "Same"), [nameless(7)])
        self.assertEqual((first, second), ({"5": 1, "9": 2}, {"7": 1}))
        again = console_api._unnamed_numbers(reader, console_api._numbering_key("0101", "Other name"), [nameless(9), nameless(5)])
        self.assertEqual(again, {"9": 2, "5": 1})  # the same player's id, however it is written: the same numbers
        by_name = lambda base_id: console_api._unnamed_numbers(reader, console_api._numbering_key(None, " Same "), [nameless(base_id)])
        self.assertEqual((by_name(3), by_name(4)), ({"3": 1}, {"4": 2}))  # no id given: the name, trimmed and in any case

    def test_a_placeholder_name_is_found_whatever_surrounds_it(self):
        for name in ("", " ", "Totem_Patent", " Totem_Patent ", None, SHAPED, "Camp " + SHAPED):
            self.assertTrue(console_api._nameless({"name": name}), repr(name))
        for name in ("Camp", "Unnamed base 1", "0"):
            self.assertFalse(console_api._nameless({"name": name}), repr(name))

    def test_a_real_name_met_only_on_the_second_list_is_a_known_residual(self):
        """The two lists are read one after the other. When the storage view lacks a base really called "Unnamed base 1" and the tab lists
        it, the dropped base already holds that number from the first list, so the tab shows two bases under one name. Stated in the
        CHANGELOG; this pins what happens (the numbers of the first list are never changed behind it)."""
        class Reader:
            pass

        reader, key = Reader(), "id:1"
        dropped, real = {"base_id": 6, "name": SHAPED}, {"base_id": 5, "name": "Unnamed base 1"}
        self.assertEqual(console_api._unnamed_numbers(reader, key, [dropped]), {"6": 1})  # the storage view: base 5 is not on it
        self.assertEqual(console_api._unnamed_numbers(reader, key, [real, dropped]), {"6": 1})  # the tab: both are "Unnamed base 1"

    def test_a_dropped_name_and_a_console_placeholder_share_one_numbering(self):
        def plant(rig):
            self.two_bases(rig, "Camp " + SHAPED, "")
        data, _ = self.built(plant)
        self.assertEqual([b["name"] for b in data["player"]["bases"]], ["Unnamed base 1", "Unnamed base 2"])
        self.assertEqual([b["name"] for b in data["player"]["storage"]["bases"]], ["Unnamed base 1", "Unnamed base 2"])

    def test_a_sietch_name_shaped_like_a_platform_id_gives_the_numbered_name_and_the_dataset_is_built(self):
        """Issue 302: the Sietch name reached the dataset unchecked, so one such name made every dataset of that server unusable."""
        def plant(rig):
            self.two_bases(rig, "BaseAaa", "BaseCcc")
            self.table("Sietch " + SHAPED, SHAPED)
        data, _ = self.built(plant)
        self.assertEqual([b["sietch"] for b in data["player"]["storage"]["bases"]], ["Partition 1", "Partition 2"])
        self.assertEqual([b["name"] for b in data["player"]["storage"]["bases"]], ["BaseAaa", "BaseCcc"])  # nothing else was lost

    def test_one_shaped_sietch_name_leaves_the_other_one_alone(self):
        def plant(rig):
            self.two_bases(rig, "BaseAaa", "BaseCcc")
            self.table("Sietch " + SHAPED, "Sietch Sample")
        data, _ = self.built(plant)
        self.assertEqual([b["sietch"] for b in data["player"]["storage"]["bases"]], ["Partition 1", "Sietch Sample"])

    def test_an_id_that_straddles_the_length_limit_of_a_name_is_dropped_whole_not_cut(self):
        """A base name is cut at 120 and a vehicle name at 80; the id begins just before each limit."""
        def plant(rig):
            rig.fake.actor_tabs["101"] = tab("101", "Aaa", [base_row(5, "b" * 112 + SHAPED)], [vehicle_row("v" * 72 + SHAPED)], guild="Example Guild")
        data, _ = self.built(plant)
        self.assertEqual(data["player"]["bases"][0]["name"], "Unnamed base 1")
        self.assertNotIn("b" * 100, json.dumps(data))  # the long name is gone whole, not kept without its tail
        self.assertNotIn("v" * 72, json.dumps(data))
        self.assertNotIn("7656119", json.dumps(data))  # not even the start of the id is left

    def test_a_name_written_with_lookalike_digits_or_separators_is_dropped_like_the_plain_one(self):
        """Issue 359, planted the way the plain id is: a base, a container, a guild, a vehicle and the Sietch, each holding the look-alike."""
        for what, text in LOOKALIKES.items():
            def plant(rig):
                rig.fake.actor_tabs["101"] = tab("101", "Aaa", [base_row(5, "Camp " + text)], [vehicle_row("Hopper " + text)], guild=text)
                rig.fake.bases[0]["name"] = "Camp " + text
                fake_console.BOXES[5][0]["name"] = "Crate " + text
                guilds = [{"guild_id": "79", "guild_name": text, "member_count": 2}]
                patch = mock.patch.object(fake_console, "GUILDS", guilds)
                patch.start()
                self.addCleanup(patch.stop)
                self.table("Sietch " + text, text)
            with self.subTest(what):
                data, _ = self.built(plant)
                shown = json.dumps(data, ensure_ascii=False)
                self.assertNotIn(text, shown)
                self.assertNotIn(text.replace(" ", ""), shown)
                self.assertEqual(build_hosted.forbidden_keys(data), [])
                (base,) = data["player"]["bases"]
                self.assertEqual(base["name"], "Unnamed base 1")  # a dropped name is a nameless base (issue 304), never a field left out
                self.assertNotIn("guild", data["player"])
                self.assertEqual(data["player"]["vehicles"][0]["name"], "")
                (stored,) = data["player"]["storage"]["bases"]
                self.assertEqual(stored["name"], "Unnamed base 1")
                self.assertEqual(stored["sietch"], "Partition 1")
                self.assertEqual([c["name"] for c in stored["containers"]], ["Medium Storage"])
                self.assertEqual(stored["containers"][0]["items"][0]["item"], "OilAaa")  # the rest of the dataset is there

    def test_every_carried_text_field_at_once_with_two_bases_and_the_sietch_still_builds_the_dataset(self):
        def plant(rig):
            self.two_bases(rig, "Camp " + SHAPED, SHAPED, base_type="Type " + SHAPED, map="Map" + SHAPED)
            found = rig.fake.actor_tabs["101"]
            found[""]["player"].update(character_name="Aaa " + SHAPED, faction="House " + SHAPED, map="Map" + SHAPED, guild=SHAPED)
            found["vehicles"]["rows"] = [dict(vehicle_row("Hopper " + SHAPED), type="Type " + SHAPED, map="Map" + SHAPED)]
            rig.fake.players[0] = ("101", "Aaa " + SHAPED)
            for mine in (rig.fake.bases[0], rig.fake.bases[2]):  # bases 5 and 6, the character's two (base 8 is another player's)
                mine["owner_name"], mine["map"] = "Aaa " + SHAPED, "Map" + SHAPED
            rig.fake.title = "Server " + SHAPED
            fake_console.BOXES[5][0]["name"] = "Crate " + SHAPED
            fake_console.BOXES[6][0]["name"] = SHAPED
            self.table("Sietch " + SHAPED, SHAPED + " Sietch")
            patch = mock.patch.object(fake_console, "GUILDS", [{"guild_id": "79", "guild_name": SHAPED, "member_count": 2}])
            patch.start()
            self.addCleanup(patch.stop)
        data, _ = self.built(plant)
        stored = data["player"]["storage"]["bases"]
        self.assertEqual(len(stored), 2)
        self.assertEqual([b["sietch"] for b in stored], ["Partition 1", "Partition 2"])
        self.assertEqual([c["items"][0]["item"] for b in stored for c in b["containers"]], ["OilAaa", "OilCcc"])

    def test_the_last_check_is_still_there_for_a_name_that_gets_past_the_cleaner(self):
        data, rig = self.built(lambda rig: None)
        data["player"]["overview"]["somethingNew"] = SHAPED
        self.assertTrue(build_hosted.forbidden_keys(data))


class Cleaner(unittest.TestCase):
    """The cleaner itself (tools/console_api.py), without a console."""

    def test_text_drops_a_platform_id_shape_anywhere_in_it_and_keeps_every_other_text(self):
        for text in (SHAPED, "Camp " + SHAPED, SHAPED + " Camp", "a" + SHAPED + "b", "  " + SHAPED + "  "):
            self.assertIsNone(console_api._text(text), text)
            self.assertIsNone(console_api._label(text), text)
        for text in ("Camp", "  Camp  ", "76561190123456", "7656118" + "0123456789", "7656119" + "012345678", ""):
            self.assertEqual(console_api._text(text), text.strip(), text)  # too short, or not the 7656119 shape: not an id
        self.assertEqual(console_api._text(""), "")  # as before: an empty text stays empty for _text, None for _label
        self.assertIsNone(console_api._label(""))
        for value in (None, 5, 5.5, ["x"], {"a": 1}):
            self.assertIsNone(console_api._text(value))

    def test_text_checks_the_whole_text_before_the_cut_so_an_id_cut_in_two_is_dropped_whole(self):
        """Issue 302: the check used to run after the cut, so an id that straddled the limit kept up to 16 of its 17 digits."""
        for limit in (1, 8, 40, 80, 120, 200):
            for start in range(0, limit + 20):  # the id begins before, across and after the limit: every place it can straddle
                name = "x" * start + SHAPED + "y"
                self.assertIsNone(console_api._text(name, limit), (limit, start))
                self.assertIsNone(console_api._label(name, limit), (limit, start))
        long_name = "x" * 70 + SHAPED  # the id starts at 70: a cut at 80 would keep ten of its seventeen digits
        self.assertIsNone(console_api._text(long_name, 80))
        self.assertIsNone(console_api._text(long_name, 100))
        self.assertIsNone(console_api._text("  " + long_name + "  ", 80))

    def test_text_still_cuts_a_long_name_that_holds_no_id_and_never_to_more_than_the_limit(self):
        self.assertEqual(console_api._text("x" * 300, 80), "x" * 80)
        self.assertEqual(console_api._text("  " + "x" * 300, 120), "x" * 120)
        self.assertEqual(console_api._text("x" * 70 + "7656119" + "012345678", 80), "x" * 70 + "7656119012")  # nine digits: no id; cut as before
        self.assertEqual(console_api._text("x" * 79 + "yz", 80), "x" * 79 + "y")

    def test_an_id_written_with_lookalike_digits_or_separators_is_dropped_whole_like_the_plain_one(self):
        """Issue 359: the same digits in another script, with a space, dash, dot or underscore between them, or with a zero-width character
        inside the run, are an id to a reader. Every cleaner drops the whole text (never a cut of it), alone or inside a longer name."""
        for what, text in LOOKALIKES.items():
            for name in (text, "Camp " + text, text + " Camp", " x " + text + " y ", "x" * 75 + text):
                with self.subTest(what, name=name[:12]):
                    self.assertIsNone(console_api._text(name), what)
                    self.assertIsNone(console_api._text(name, 400), what)
                    self.assertIsNone(console_api._label(name), what)
                    self.assertIsNone(console_api._unshaped(name), what)
            self.assertIsNone(console_api._tag(text.replace(" ", "")), what)
            self.assertTrue(console_api.id_shaped(text), what)
            self.assertTrue(build_hosted.id_shaped(text), what)  # the last check says the same

    def test_a_text_that_is_not_an_id_is_kept_as_written_by_both_checks(self):
        for text in KEPT:
            with self.subTest(text):
                self.assertEqual(console_api._text(text), text.strip())
                self.assertEqual(console_api._unshaped(text), text)
                self.assertFalse(console_api.id_shaped(text))
                self.assertFalse(build_hosted.id_shaped(text))
        for value in (None, 5, 5.5, ["x"], {"a": 1}, b"bytes"):
            self.assertFalse(console_api.id_shaped(value))
            self.assertFalse(build_hosted.id_shaped(value))

    def test_the_last_check_refuses_every_lookalike_wherever_it_hides_in_a_dataset(self):
        for what, text in LOOKALIKES.items():
            with self.subTest(what):
                for data in ({"player": {"x": text}}, {"a": ["fine", {"b": "Camp " + text}]}):
                    self.assertTrue([f for f in build_hosted.forbidden_keys(data) if "shaped" in f], data)
        for text in KEPT:
            self.assertEqual(build_hosted.forbidden_keys({"player": {"name": text}}), [], text)

    def test_the_two_checks_agree_on_every_sample(self):
        for text in list(LOOKALIKES.values()) + list(KEPT) + [SHAPED, "Camp " + SHAPED, "", " ", "x" * 300]:
            self.assertEqual(console_api.id_shaped(text), build_hosted.id_shaped(text), text)
        # the two copies are one function: the same source text but for the name of the shape each holds (so a change to one alone fails here)
        import inspect
        same = lambda module, shape: inspect.getsource(module.id_shaped).replace(shape, "SHAPE")
        self.assertEqual(same(console_api, "STEAM_TEXT"), same(build_hosted, "STEAM_ID"))
        self.assertEqual(console_api._BETWEEN_DIGITS.pattern, build_hosted._BETWEEN_DIGITS.pattern)

    def test_the_tools_that_only_accept_an_id_take_none_of_the_lookalikes(self):
        """hosted_pilot, hosted_spool and make_links match a whole id with fullmatch before they use it (a sign-in, a link, a queue entry): a
        lookalike is no id there, so they need no change, and this keeps it so."""
        import hosted_pilot, hosted_spool, make_links  # noqa: E402
        for name, shape in (("hosted_pilot", hosted_pilot.STEAM_ID), ("hosted_spool", hosted_spool.STEAM_ID), ("make_links", make_links.STEAM_ID)):
            self.assertIsNotNone(shape.fullmatch(SHAPED), name)
            for what, text in LOOKALIKES.items():
                self.assertIsNone(shape.fullmatch(text), (name, what))

    def test_the_id_shape_is_the_same_in_every_tool_that_checks_for_it(self):
        """Issue 302: the shape lives in several files and nothing tied them together. A change to one without the others would let a text
        pass one check and stop the dataset at the next, or the other way round."""
        import hosted_pilot, hosted_spool, make_links  # noqa: E402
        shape = console_api.STEAM_TEXT
        for name, other in (("build_hosted.STEAM_ID", build_hosted.STEAM_ID), ("hosted_spool.STEAM_ID", hosted_spool.STEAM_ID),
                            ("make_links.STEAM_ID", make_links.STEAM_ID), ("hosted_pilot.STEAM_ID", hosted_pilot.STEAM_ID)):
            self.assertEqual((other.pattern, other.flags), (shape.pattern, shape.flags), name)
        self.assertEqual((console_api.STEAM_LOW, console_api.STEAM_HIGH), (build_hosted.STEAM_LOW, build_hosted.STEAM_HIGH))
        # a sixth copy is seen: every tool that writes the shape's start is one of these, named here, so a new one is read by a person
        known = {"build_hosted.py", "console_api.py", "hosted_pilot.py", "hosted_spool.py", "make_links.py"}
        tools = os.path.join(HERE, "..", "tools")
        holders = set()
        for name in sorted(os.listdir(tools)):
            if name.endswith(".py"):
                with open(os.path.join(tools, name), encoding="utf-8") as f:
                    if "7656119" in f.read():
                        holders.add(name)
        self.assertEqual(holders, known)
        # and how many times each writes it: a second pattern inside a known file is seen too (the pattern and the bounds of the range,
        # the pattern and the sign-in address, or one pattern each)
        counts = {}
        for name in known:
            with open(os.path.join(tools, name), encoding="utf-8") as f:
                counts[name] = f.read().count("7656119")
        self.assertEqual(counts, {"build_hosted.py": 2, "console_api.py": 2, "hosted_pilot.py": 2, "hosted_spool.py": 1, "make_links.py": 1})
        # hosted_pilot also writes it inside the sign-in address it accepts: that one must take the same ids
        self.assertEqual(hosted_pilot.CLAIMED.pattern.count(shape.pattern), 1)
        # and they agree on what they see: the made-up id, with text around it, is found by both; a near miss by neither
        for text, found in (("Camp " + SHAPED, True), (SHAPED + "9", True), ("7656118" + "0123456789", False), ("7656119" + "012345678", False)):
            self.assertEqual(bool(shape.search(text)), found, text)
            self.assertEqual(bool(build_hosted.STEAM_ID.search(text)), found, text)
        for number, found in ((int(SHAPED), True), (console_api.STEAM_LOW, True), (console_api.STEAM_HIGH, True),
                              (console_api.STEAM_LOW - 1, False), (console_api.STEAM_HIGH + 1, False)):
            self.assertEqual(console_api._amount(number) is None, found, number)
            self.assertEqual(build_hosted.steam_number(number), found, number)

    def test_unshaped_leaves_a_name_whole_and_drops_one_shaped_like_an_id_of_any_type(self):
        self.assertEqual(console_api._unshaped("x" * 300), "x" * 300)  # never cut
        self.assertEqual(console_api._unshaped(None), None)
        self.assertEqual(console_api._unshaped(12), 12)
        self.assertIsNone(console_api._unshaped("Camp " + SHAPED))
        self.assertIsNone(console_api._unshaped(int(SHAPED)))


class SietchOverride(unittest.TestCase):
    """The operator's own Sietch names (sietches in server.json) are cleaned like the console's (issue 302)."""

    def setUp(self):
        self.fake = fake_console.FakeConsole()
        self.addCleanup(self.fake.close)

    def sietches(self, override):
        console = console_api.Console(self.fake.url, fake_console.KEY, sleep=lambda seconds: None)
        self.addCleanup(console.close)
        feed = console_api.fetch(console, "Tester", sietch_override=override)
        self.warnings = feed["warnings"]
        return [b["sietch"] for b in feed["player"]["bases"]]

    def test_a_shaped_name_of_the_operator_is_said_in_a_warning_by_its_partition_only(self):
        self.assertEqual(self.sietches({"1": "Mine"}), ["Mine", "Sietch Sample"])
        self.assertFalse([w for w in self.warnings if "server.json" in w])  # a clean name says nothing (the stand-in's leftover base does)
        self.sietches({"1": "Mine " + SHAPED, "2": "Camp"})
        (said,) = [w for w in self.warnings if "server.json" in w]
        self.assertIn("partition 1", said)
        self.assertNotIn("7656119", said)
        self.assertNotIn("Mine", said)

    def test_a_shaped_name_of_the_operator_is_set_aside_for_the_consoles_clean_name(self):
        self.assertEqual(self.sietches({"1": "Mine"}), ["Mine", "Sietch Sample"])
        # a shaped name of the operator's is set aside before the console is asked, so the console's own clean name stands
        self.assertEqual(self.sietches({"1": "Mine " + SHAPED, "2": SHAPED}), ["Sietch Example", "Sietch Sample"])
        self.assertEqual(self.sietches({"1": "Mine " + SHAPED}), ["Sietch Example", "Sietch Sample"])
        self.assertEqual(self.sietches({"1": "Mine " + SHAPED, "2": "Camp"}), ["Sietch Example", "Camp"])

    def test_with_no_name_from_the_console_a_shaped_name_gives_the_numbered_name(self):
        self.fake.override["/api/sietches/dimensions"] = (403, {"error": "missing scope"})
        self.assertEqual(self.sietches({"1": "Mine " + SHAPED, "2": "Camp"}), ["Partition 1", "Camp"])

    def test_a_shaped_name_from_the_console_gives_the_numbered_name(self):
        with mock.patch.object(fake_console, "TABLE", "DIMENSION  DISPLAY NAME    PASSWORD\n0          Sietch " + SHAPED + "  (unset)\n1          Fine  (set)\n"):
            self.assertEqual(self.sietches({}), ["Partition 1", "Fine"])

    def test_the_fallback_for_an_unnamed_sietch_is_never_the_text_of_a_real_name(self):
        """Issue 360: an operator's name that reads "Partition 2" must not be mistaken for the fallback of partition 2."""
        self.fake.override["/api/sietches/dimensions"] = (403, {"error": "missing scope"})
        self.assertEqual(self.sietches({"1": "Partition 2"}), ["Partition 2", "Partition 2 (unnamed)"])
        self.assertEqual(self.sietches({"1": "partition 2"}), ["partition 2", "Partition 2 (unnamed)"])
        self.assertEqual(self.sietches({"1": "Camp"}), ["Camp", "Partition 2"])

    def test_the_fallback_checks_the_partition_number(self):
        fallback = console_api._partition_fallback
        self.assertEqual(fallback("7", set()), "Partition 7")
        self.assertEqual(fallback("7", {"partition 7"}), "Partition 7 (unnamed)")
        for odd in (SHAPED, "-1", "", "12 34", "1234567", "Partition 1"):
            with self.subTest(odd):
                self.assertEqual(fallback(odd, set()), "Partition (no number 1)")
                self.assertNotIn("7656119", fallback(odd, set()))
        # two odd ones are told apart by their place among the odd ones (never by the value, which may be an id)
        odds = sorted([SHAPED, "1234567"])
        self.assertEqual([fallback(o, set(), odds) for o in odds], ["Partition (no number 1)", "Partition (no number 2)"])
        self.assertNotIn("7656119", " ".join(fallback(o, set(), odds) for o in odds))


if __name__ == "__main__":
    unittest.main()

