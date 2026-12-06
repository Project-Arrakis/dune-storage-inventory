"""Region names (issue 177, part of 129): a position on a map becomes a name, never a number.

The nearest-marker rule is checked against an independent answer: the vectors below were worked out by the Console's own SQL (the nearest
fixed world marker with a region, on a game server's marker table), not by the code under test. The Houses' fixed places come from the Tau
editor's table of the Hagga Basin places, whose area numbers are the ones the game's own markers carry in those spots.
"""
import json, math, os, re, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import regions  # noqa: E402

NAMES = {2: "Western Vermillius Gap", 3: "Hagga Rift", 4: "Mysa Tarill", 5: "Eastern Shield Wall", 6: "The O'odham", 7: "Jabal Eifrit Al-janub",
         8: "Western Shield Wall", 11: "Sheol", 12: "Hagga Basin South", 13: "Jabal Eifrit Al-sharq", 14: "Eastern Vermillius Gap",
         16: "Jabal Eifrit Al-gharb"}
# (x, y, area) from the Console's SQL, picked where the nearest region leads the next one by more than 30 metres
ORACLE = [(-400000, -420000, 8), (-400000, -330000, 6), (-400000, -240000, 6), (-400000, -150000, 4), (-400000, -60000, 4), (-400000, 30000, 11),
          (-400000, 120000, 11), (-310000, -420000, 8), (-220000, -240000, 5), (-220000, 30000, 2), (-130000, -330000, 5), (-130000, -60000, 2),
          (-130000, 210000, 12), (-130000, 300000, 12), (-40000, -330000, 16), (-40000, -150000, 16), (50000, -150000, 7), (50000, 30000, 14),
          (140000, -420000, 13), (140000, -330000, 13), (140000, -240000, 3), (140000, -150000, 7), (140000, 30000, 14), (230000, -240000, 3)]
# the fixed places of the Houses' representatives on the Hagga Basin (x, y, area). One place of the Tau table is left out on purpose: its area
# number there (4) is a known slip; the game's own marker in that spot carries 6, which is what the lookup gives.
HOUSE_PLACES = [(20712, 225883, 12), (260395, -2542, 3), (306154, -30677, 3), (-107198, -228884, 5), (320154, 77064, 14), (216722, -283171, 13),
                (-271053, -425184, 8), (95585, -175300, 7), (278987, 11351, 3), (-17641, -20655, 2), (-41960, -229566, 5),
                (-32588, -312768, 16), (-219649, -163672, 4), (285447, -125154, 3), (193124, 3142, 14), (-51671, -234471, 5), (-315868, 39346, 11)]


class Names(unittest.TestCase):
    def test_the_twelve_names_are_the_games_and_none_holds_a_digit(self):
        table = regions._NAMES["HaggaBasin"]
        self.assertEqual(table, NAMES)
        for name in table.values():
            self.assertNotRegex(name, r"[0-9]")

    def test_every_marker_stands_in_a_named_region_and_every_region_has_markers(self):
        points = regions._MARKERS["HaggaBasin"]
        self.assertGreater(len(points), 500)
        self.assertEqual({a for _, _, a in points}, set(NAMES))
        self.assertEqual(len(points), len(set(points)))  # no marker twice

    def test_the_data_file_is_columns_of_equal_length(self):
        with open(regions.DATA_FILE, encoding="utf-8") as f:
            data = json.load(f)
        cols = data["markers"]["HaggaBasin"]
        self.assertEqual(sorted(cols), ["area", "x", "y"])
        self.assertEqual(len({len(c) for c in cols.values()}), 1)


class Lookup(unittest.TestCase):
    def test_a_position_gets_the_region_of_the_nearest_marker_as_the_consoles_own_query_says(self):
        for x, y, area in ORACLE:
            self.assertEqual(regions.region_of("HaggaBasin", x, y), NAMES[area], (x, y))

    def test_the_houses_fixed_places_get_the_region_of_their_area(self):
        for x, y, area in HOUSE_PLACES:
            self.assertEqual(regions.region_of("HaggaBasin", x, y), NAMES[area], (x, y))

    def test_the_map_may_be_spelled_as_the_console_or_the_page_spells_it(self):
        for spelling in ("HaggaBasin", "Hagga Basin", "hagga_basin", " HaggaBasin "):
            self.assertEqual(regions.region_of(spelling, 140000, -240000), "Hagga Rift", spelling)

    def test_numbers_may_come_as_floats_and_the_answer_is_the_same(self):
        self.assertEqual(regions.region_of("HaggaBasin", 140000.5, -240000.25), "Hagga Rift")

    def test_the_deep_desert_is_exactly_deep_desert_wherever_it_is(self):
        for spelling in ("DeepDesert", "Deep Desert", "deep_desert", "DeepDesert_1", "DeepDesert_12", "DeepDesert1"):
            for pos in ((0, 0), (693699, 866212), (-755998, 906988), (None, None), ("x", "y")):
                self.assertEqual(regions.region_of(spelling, *pos), "Deep Desert", (spelling, pos))

    def test_a_map_with_no_named_regions_gives_its_own_name(self):
        self.assertEqual(regions.region_of("Arrakeen", 3622, -3222), "Arrakeen")
        self.assertEqual(regions.region_of("HarkoVillage", 9978, 11503), "Harko Village")
        self.assertEqual(regions.region_of("SandfliesFortress", 1, 2), "Sandflies Fortress")
        self.assertEqual(regions.region_of("TheRuinsOfTsimpo", 1, 2), "The Ruins Of Tsimpo")

    def test_a_missing_or_unusable_position_gives_the_maps_own_name_never_a_guess_and_never_a_number(self):
        for pos in ((None, None), (None, 5), (5, None), ("5", "6"), (True, False), (math.nan, 1), (1, math.inf), (-math.inf, 0), (1e300, 1e300), ([], {})):
            self.assertEqual(regions.region_of("HaggaBasin", *pos), "Hagga Basin", pos)

    def test_no_usable_map_gives_none(self):
        for bad in (None, "", "   ", 5, [], {}, "12345", "A" * 200, "Map #4", "Pos (1, 2)", "X7Y9", "Survival_1_2_3"):
            self.assertIsNone(regions.region_of(bad, 1, 2), bad)

    def test_a_trailing_layout_number_is_not_part_of_a_maps_name(self):
        self.assertEqual(regions.map_label("SomePlace_2"), "Some Place")
        self.assertEqual(regions.map_label("Survival_1"), "Survival")

    def test_a_sweep_over_every_map_never_yields_a_digit_or_an_unknown_name(self):
        allowed = set(NAMES.values()) | {"Hagga Basin", "Deep Desert", "Arrakeen", "Harko Village"}
        for game_map in ("HaggaBasin", "DeepDesert", "Arrakeen", "HarkoVillage"):
            for x in range(-500000, 500001, 50000):
                for y in range(-500000, 500001, 50000):
                    got = regions.region_of(game_map, x, y)
                    self.assertIn(got, allowed, (game_map, x, y))
                    self.assertNotRegex(got, r"[0-9]")

    def test_the_hagga_basin_is_all_covered_by_the_twelve_names_inside_the_map(self):
        seen = {regions.region_of("HaggaBasin", x, y) for x in range(-440000, 340001, 20000) for y in range(-440000, 340001, 20000)}
        self.assertEqual(seen, set(NAMES.values()))

    def test_the_module_keeps_no_position(self):
        # only the data file is read, once, at import; the function holds no state between calls
        before = regions._MARKERS
        regions.region_of("HaggaBasin", 123456, 654321)
        self.assertIs(regions._MARKERS, before)
        src = open(os.path.join(HERE, "..", "tools", "regions.py"), encoding="utf-8").read()
        self.assertNotRegex(src, r"\b(print|logging)\b")  # nothing is printed or logged


if __name__ == "__main__":
    unittest.main()
