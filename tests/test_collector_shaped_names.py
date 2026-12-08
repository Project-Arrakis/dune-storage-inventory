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
        self.assertNotIn("name", base)
        self.assertEqual(base["type"], "Fief")  # the rest of the row stays
        self.assertEqual(data["player"]["guild"]["name"], "Example Guild")

    def test_a_base_name_shaped_like_a_platform_id_is_dropped_from_the_storage_view(self):
        def plant(rig):
            rig.fake.bases[0]["name"] = "Camp " + SHAPED
        data, _ = self.built(plant)
        (base,) = data["player"]["storage"]["bases"]
        self.assertEqual(base["name"], "")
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

    def test_text_checks_what_it_keeps_so_an_id_cut_in_two_is_no_id(self):
        long_name = "x" * 70 + SHAPED  # the id starts at 70: the cut at 80 leaves ten of its seventeen digits
        kept = console_api._text(long_name, 80)
        self.assertEqual(len(kept), 80)
        self.assertNotRegex(kept, console_api.STEAM_TEXT)
        self.assertIsNone(console_api._text(long_name, 100))  # whole inside the limit: dropped

    def test_unshaped_leaves_a_name_whole_and_drops_one_shaped_like_an_id_of_any_type(self):
        self.assertEqual(console_api._unshaped("x" * 300), "x" * 300)  # never cut
        self.assertEqual(console_api._unshaped(None), None)
        self.assertEqual(console_api._unshaped(12), 12)
        self.assertIsNone(console_api._unshaped("Camp " + SHAPED))
        self.assertIsNone(console_api._unshaped(int(SHAPED)))


if __name__ == "__main__":
    unittest.main()

