"""The name a character gets when its own was dropped for holding the shape of a platform id (issue 304).

The dataset builder calls it "Character N". The collector always gave it N = 1, so two such characters of one player shared a name in the
page's character switch. N is now the place of the character among the player's characters that were dropped the same way, by actor
number, skipping a number that a real name of another of the player's characters already reads as.
Every planted id is built from parts so that no public-safety scan reads it as real.
"""
import json, os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import hosted_collector  # noqa: E402
from test_hosted_collector import SID_A, SID_B, Rig, base_row, tab, vehicle_row  # noqa: E402

SHAPED_A = "7656119" + "0123456789"  # a platform id's shape (made up)
SHAPED_B = "7656119" + "0123456780"


def named(rig, actor, name):
    """The console lists `actor` under `name` everywhere it says it (the list, the profile, the bases' owner)."""
    rig.fake.players = [(a, name if a == actor else n) for a, n in rig.fake.players]
    rig.fake.actor_tabs[actor] = tab(actor, name, [base_row(5 if actor == "101" else 8, "BaseAaa" if actor == "101" else "BaseBbb")], [vehicle_row("Veh" + actor)])


def add_sibling(rig, actor, name, sid=SID_A):
    rig.fake.players.append((actor, name))
    rig.fake.platforms[actor] = {"platform_id": sid, "platform_name": "Steam"}
    rig.fake.actor_tabs[actor] = tab(actor, name, [], [])


class FallbackNumber(unittest.TestCase):
    def collector(self, listing, profiles):
        rig = Rig(self)
        collector = rig.start()
        collector.listing = dict(listing)
        collector.profiles = {a: (h, 0.0) for a, h in profiles.items()}
        return collector

    def test_a_character_that_is_alone_is_number_one(self):
        c = self.collector({"101": SHAPED_A}, {"101": "h1"})
        self.assertEqual(c.fallback_number("101"), 1)
        self.assertEqual(self.collector({"101": SHAPED_A}, {}).fallback_number("101"), 1)  # no profile read: alone

    def test_two_characters_of_one_player_dropped_the_same_way_get_two_numbers_by_actor_number_whatever_the_listing_order(self):
        for listing in ({"101": SHAPED_A, "103": SHAPED_B}, {"103": SHAPED_B, "101": SHAPED_A}):
            c = self.collector(listing, {"101": "h1", "103": "h1"})
            self.assertEqual((c.fallback_number("101"), c.fallback_number("103")), (1, 2))

    def test_the_numbers_are_by_actor_number_not_by_text(self):
        c = self.collector({"9": SHAPED_A, "10": SHAPED_B}, {"9": "h1", "10": "h1"})
        self.assertEqual((c.fallback_number("9"), c.fallback_number("10")), (1, 2))

    def test_only_the_dropped_characters_of_the_same_player_are_counted(self):
        c = self.collector({"101": SHAPED_A, "102": SHAPED_B, "103": "Aaa Alt"}, {"101": "h1", "102": "h2", "103": "h1"})
        self.assertEqual((c.fallback_number("101"), c.fallback_number("102")), (1, 1))  # 102 is another player's; 103 has its own name

    def test_a_number_a_real_name_already_says_is_skipped(self):
        c = self.collector({"101": SHAPED_A, "103": "Character 1"}, {"101": "h1", "103": "h1"})
        self.assertEqual(c.fallback_number("101"), 2)
        c = self.collector({"101": SHAPED_A, "103": SHAPED_B, "104": "character 2"}, {"101": "h1", "103": "h1", "104": "h1"})
        self.assertEqual((c.fallback_number("101"), c.fallback_number("103")), (1, 3))

    def test_players_whose_profile_could_not_be_read_are_never_taken_for_one_player(self):
        c = self.collector({"101": SHAPED_A, "103": SHAPED_B}, {"101": hosted_collector.UNKNOWN, "103": hosted_collector.UNKNOWN})
        self.assertEqual((c.fallback_number("101"), c.fallback_number("103")), (1, 1))
        c = self.collector({"101": SHAPED_A, "103": SHAPED_B}, {"101": None, "103": None})
        self.assertEqual((c.fallback_number("101"), c.fallback_number("103")), (1, 1))


class Built(unittest.TestCase):
    def test_two_characters_of_one_player_with_dropped_names_are_built_as_character_1_and_character_2(self):
        rig = Rig(self)
        named(rig, "101", "Aaa " + SHAPED_A)
        add_sibling(rig, "103", "Alt " + SHAPED_B)
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual((counts["built"], counts["dropped"]), (1, 0), rig.logbuf.getvalue())
        self.assertEqual(len(rig.rows()), 2)
        names = []
        for row in rig.rows():
            with open(os.path.join(rig.datasets, row["dataset"]), encoding="utf-8") as f:
                names.append(json.load(f)["player"]["overview"]["characterName"])
        self.assertEqual(sorted(names), ["Character 1", "Character 2"])

    def test_a_character_with_a_name_keeps_it_and_the_dropped_one_is_still_number_one(self):
        rig = Rig(self)
        add_sibling(rig, "103", "Alt " + SHAPED_B)
        rig.ask(SID_A)
        rig.run()
        names = []
        for row in rig.rows():
            with open(os.path.join(rig.datasets, row["dataset"]), encoding="utf-8") as f:
                names.append(json.load(f)["player"]["overview"]["characterName"])
        self.assertEqual(sorted(names), ["Aaa", "Character 1"])


if __name__ == "__main__":
    unittest.main()
