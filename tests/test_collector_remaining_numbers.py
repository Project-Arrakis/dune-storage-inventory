"""Issue 360, the four numbered points (the rest of the collector's number guard, after the earlier fix for the plain-number fields).

(1) the figures that were still read as plain numbers, (2) the wallet's Solari fallback and its message, (3) the exchange's total in the
portal's market view, (4) the Partition fallback and the partition number. Points 1 and 2 were made true by the earlier change; their
tests here keep them so. Every planted number is built from parts so that no public-safety scan reads it as real.
"""
import copy, json, os, sys, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import console_api, fake_console  # noqa: E402
from test_collector_id_range_numbers import ID_NUMBER, ID_TEXT, ROWS  # noqa: E402


class RemainingNumbers(unittest.TestCase):
    """The four points of issue 360, one test each (point 4 has two)."""

    def setUp(self):
        self.fake = fake_console.FakeConsole()
        self.addCleanup(self.fake.close)
        self.fake.players = [("101", "Tester")]
        self.fake.tabs = True

    def console(self):
        console = console_api.Console(self.fake.url, fake_console.KEY, sleep=lambda seconds: None)
        self.addCleanup(console.close)
        return console

    def edited(self, route, edit):
        answer = copy.deepcopy(fake_console.PLAYER_ROUTES[route])
        edit(answer)
        return answer

    def test_point_1_a_base_count_a_member_count_a_fuel_figure_and_a_box_size_in_the_range_leave_only_their_field(self):
        tabs = copy.deepcopy(fake_console.TAB_ROUTES)
        tabs["bases"]["rows"][0].update(piece_count=ID_NUMBER, placeable_count=-ID_NUMBER, generatorFuelCapacity=ID_TEXT,
                                        generatorRuntimeSeconds=ID_TEXT + "0")
        tabs["vehicles"]["rows"][0].update(current_fuel=ID_TEXT, max_fuel=ID_NUMBER)
        guilds = [dict(g, member_count=ID_TEXT) for g in fake_console.GUILDS]
        box = dict(fake_console.BOXES[5][0], maxSlots=ID_NUMBER)
        with mock.patch.dict(fake_console.TAB_ROUTES, tabs), mock.patch.object(fake_console, "GUILDS", guilds), \
                mock.patch.dict(fake_console.BOXES, {5: [box]}):
            tab_feed = console_api.portal_player(self.console(), "Tester")
            storage_feed = console_api.fetch(self.console(), "Tester")
        for feed in (tab_feed, storage_feed):
            self.assertNotIn(ID_TEXT, json.dumps(feed))
        base = tab_feed["player"]["bases"][0]
        for key in ("buildingCount", "placeableCount", "generatorFuelCapacity", "generatorRuntimeSeconds"):
            self.assertNotIn(key, base)
        self.assertEqual((base["name"], base["generatorCount"], base["fuelCells"]), ("Example Base A", 16, 5882))  # the others stay
        vehicle = tab_feed["player"]["vehicles"][0]
        self.assertNotIn("fuel", vehicle)
        self.assertNotIn("max_fuel", vehicle)
        self.assertEqual(vehicle["condition_percent"], 90)
        self.assertNotIn("membershipCount", tab_feed["player"]["guild"])
        self.assertEqual(tab_feed["player"]["guild"]["name"], "Example Guild")
        self.assertNotIn("maxSlots", storage_feed["player"]["storage"]["containers"][0])

    def test_point_2_a_solari_row_with_no_balance_is_not_replaced_by_a_later_solari_label_and_the_message_agrees(self):
        def edit(answer):
            del answer["rows"][0]["balance"]  # the first Solari row says no balance at all (not an id-range one)
            answer["rows"].append({"label": "Solari Reserve", "balance": 42})
        said = []
        with mock.patch.dict(fake_console.PLAYER_ROUTES, {"currency": self.edited("currency", edit)}):
            status = console_api.player_status(self.console(), "Tester", said.append)
        self.assertNotIn("solarisWallet", status)
        self.assertNotIn(42, [status.get("solarisWallet"), status.get("houseCredit")])
        (line,) = [t for t in said if "Wallet" in t]
        self.assertIn("left out", line)
        self.assertNotIn("no Solari row found", line)

    def test_point_3_an_exchange_list_cut_at_the_most_with_no_total_reports_no_total_in_the_view_too(self):
        import build_portal
        cut = [{"displayName": "Item %d" % n, "listingCount": 1, "totalUnits": 2, "lowestPrice": 3} for n in range(build_portal.MAX_ITEMS)]
        view = build_portal.market_view({"exchangeOverview": {"items": cut}})
        self.assertIn("itemsTotal", view)  # the key stays (a refresh must not look poorer)
        self.assertIsNone(view["itemsTotal"])  # not reported: never the number held, which would understate the exchange
        self.assertEqual(len(view["items"]), build_portal.MAX_ITEMS)
        self.assertIsNone(build_portal.market_view({"exchangeOverview": {"items": cut, "itemsTotal": "x"}})["itemsTotal"])
        self.assertEqual(build_portal.market_view({"exchangeOverview": {"items": cut, "itemsTotal": 400}})["itemsTotal"], 400)
        short = build_portal.market_view({"exchangeOverview": {"items": cut[:7]}})  # a list that was read to its end: its own count
        self.assertEqual((short["itemsTotal"], short["exchange"]["uniqueItems"]), (7, 7))
        self.fake.override["/api/exchange/items"] = (200, {"capabilities": {"exchange": True}, "rows": ROWS(50), "totalItems": ID_TEXT,
                                                          "totalCount": ID_TEXT, "categories": []})
        self.fake.exchange_items = 250
        overview = console_api._exchange_items(self.console())
        self.assertNotIn("itemsTotal", overview)
        self.assertIsNone(build_portal.market_view({"exchangeOverview": overview})["itemsTotal"])

    def test_point_4_a_base_in_a_partition_numbered_in_the_range_is_shown_by_no_number_and_carries_no_partition_id(self):
        bases = [dict(b) for b in fake_console.BASES]
        bases[0]["partition_id"] = ID_TEXT
        bases[1]["partition_id"] = ID_NUMBER + 1
        self.fake.bases = bases
        feed = console_api.fetch(self.console(), "Tester")
        self.assertNotIn(ID_TEXT, json.dumps(feed))
        shown = feed["player"]["bases"]
        self.assertEqual([b["sietch"] for b in shown], ["Partition (no number 1)", "Partition (no number 2)"])
        for b in shown:
            self.assertNotIn("partitionId", b)
        # an ordinary partition number is still carried and still named by it
        self.fake.bases = list(fake_console.BASES)
        plain = console_api.fetch(self.console(), "Tester")["player"]["bases"]
        self.assertEqual([(b["partitionId"], b["sietch"]) for b in plain], [(1, "Sietch Example"), (2, "Sietch Sample")])

    def test_point_4_the_fallback_is_never_the_text_of_a_real_name_however_many_real_names_look_like_it(self):
        fallback = console_api._partition_fallback
        self.assertEqual(fallback("2", set()), "Partition 2")
        self.assertEqual(fallback("2", {"partition 2"}), "Partition 2 (unnamed)")
        self.assertEqual(fallback("2", {"partition 2", "partition 2 (unnamed)"}), "Partition 2 (unnamed 2)")
        self.assertEqual(fallback("2", {"partition 2", "partition 2 (unnamed)", "partition 2 (unnamed 2)"}), "Partition 2 (unnamed 3)")
        taken = {"partition (no number 1)"}
        self.assertEqual(fallback(ID_TEXT, taken), "Partition (no number 1) (unnamed)")
        for odd in (ID_TEXT, ID_TEXT + "0", "-" + ID_TEXT, "12345678", "1 2"):
            with self.subTest(odd):
                name = fallback(odd, set())
                self.assertEqual(name, "Partition (no number 1)")
                self.assertFalse(console_api.id_shaped(name))


if __name__ == "__main__":
    unittest.main()
