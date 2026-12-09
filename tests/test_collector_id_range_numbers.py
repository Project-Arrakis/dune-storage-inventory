"""A number in the range of platform ids must drop one field, not stop the whole dataset (issue 303).

The hosted build's last check (build_hosted.forbidden_keys) refuses a dataset that holds any number in the range of 17-digit platform ids.
The collector's amount helper (console_api._amount) leaves such a number out, but the wallet figures and the exchange's prices, stock and
counts were copied as plain numbers, so one value stopped the dataset. The exchange is server-wide and set by other players: one value
there stopped every player's dataset. These tests plant such a number in each of those fields, once at a time, and look at what is kept.
Every planted number is built from parts so that no public-safety scan reads it as real.
"""
import copy, json, os, sys, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import build_hosted, console_api, fake_console  # noqa: E402
from test_hosted_collector import SID_A, Rig  # noqa: E402

ID_NUMBER = int("76561190" + "123456789")  # inside the range of platform ids (made up)
ID_TEXT = str(ID_NUMBER)  # the console sends big counts as text
# the stand-in console's own answers, kept before any test patches them (a test builds its answer from these, never from a patched one)
ROWS, STATS, BUYBACK = fake_console.exchange_rows, dict(fake_console.EXCHANGE_STATS), copy.deepcopy(fake_console.EXCHANGE_BUYBACK)


def patched(case, target, name, value):
    patch = mock.patch.object(target, name, value)
    patch.start()
    case.addCleanup(patch.stop)


class Amounts(unittest.TestCase):
    def setUp(self):
        self.fake = fake_console.FakeConsole()
        self.addCleanup(self.fake.close)
        self.fake.players = [("101", "Tester")]
        self.fake.tabs = True

    def console(self):
        console = console_api.Console(self.fake.url, fake_console.KEY, sleep=lambda seconds: None)
        self.addCleanup(console.close)
        return console

    def wallet(self, **changes):
        """player_status with some of the wallet's routes changed: route name -> a function that edits a copy of its answer."""
        routes = {}
        for route, edit in changes.items():
            routes[route] = copy.deepcopy(fake_console.PLAYER_ROUTES[route])
            edit(routes[route])
        with mock.patch.dict(fake_console.PLAYER_ROUTES, routes):
            return console_api.player_status(self.console(), "Tester")

    def test_a_negative_or_longer_number_that_holds_the_id_shape_is_no_amount_either(self):
        """The id's 17 digits are in the dataset whatever the sign and whatever follows them, so both are dropped, and the last check
        (build_hosted.steam_number) says the same for each, as a number and as the console's text."""
        longer = ID_TEXT + "0"  # 18 digits, above the range, the id as its first 17
        for what, value in (("negative text", "-" + ID_TEXT), ("negative number", -ID_NUMBER), ("18 digits, text", longer),
                            ("18 digits, number", int(longer)), ("20 digits, number", int(ID_TEXT + "000")),
                            ("a float", float(ID_NUMBER)), ("a negative float", -float(ID_NUMBER)), ("a longer float", float(int(longer))),
                            ("a plain number in the range", ID_NUMBER)):
            with self.subTest(what):
                self.assertIsNone(console_api._amount(value))
                number = value if not isinstance(value, str) else int(value)
                self.assertTrue(build_hosted.steam_number(number))
        for value in (0, -5, 12345, "100097031961", -100097031961, 76561189999999999, 1e20, 12.5):  # nothing like an id is kept as before
            with self.subTest(value):
                self.assertEqual(console_api._amount(value), console_api._num(value))
                self.assertIsNotNone(console_api._amount(value))
                self.assertFalse(build_hosted.steam_number(value))
        # a lookalike (the number split by a space) is no number at all to the amount helper; other lookalikes are not covered here
        self.assertIsNone(console_api._amount(ID_TEXT[:7] + " " + ID_TEXT[7:]))

    def test_a_negative_or_longer_wallet_balance_and_exchange_price_is_left_out_and_the_rest_stays(self):
        def row(value):
            def edit(answer):
                answer["rows"][0]["balance"] = value
            return edit

        for value in ("-" + ID_TEXT, -ID_NUMBER, ID_TEXT + "0", int(ID_TEXT + "0000")):
            with self.subTest("balance", value=value):
                status = self.wallet(currency=row(value))
                self.assertEqual(build_hosted.forbidden_keys(status), [])
                self.assertNotIn("solarisWallet", status)
                self.assertEqual(status["houseCredit"], 100063230)
                self.assertEqual([r["label"] for r in status["currencies"]], ["House Credit", "Scrip"])
            with self.subTest("price", value=value):
                rows = ROWS(3)
                rows[1]["lowest_price"] = value
                _, items, _ = self.exchange(rows=rows)
                self.assertEqual(build_hosted.forbidden_keys(items), [])
                self.assertNotIn("lowestPrice", items["items"][1])
                self.assertEqual([i["lowestPrice"] for i in (items["items"][0], items["items"][2])], [10, 12])

    def test_the_wallet_as_the_console_sends_it_is_all_there(self):
        status = self.wallet()
        self.assertEqual((status["solarisBackpack"], status["iceBackpack"], status["solarisWallet"], status["houseCredit"]),
                         (0, 12345, 100097031961, 100063230))
        self.assertEqual([r["label"] for r in status["currencies"]], ["Solari Credit", "House Credit", "Scrip"])

    def test_a_wallet_figure_in_the_range_of_platform_ids_is_left_out_and_the_rest_stays(self):
        def row(label, value):
            def edit(answer):
                for r in answer["rows"]:
                    if r["label"] == label:
                        r["balance"] = value
            return edit

        cases = (("solaris in the backpack", {"solaris-coin": lambda a: a.update(total=ID_NUMBER)}, "solarisBackpack", None),
                 ("ice in the backpack, as text", {"processed-ice": lambda a: a.update(total=ID_TEXT)}, "iceBackpack", None),
                 ("Solari balance, as text", {"currency": row("Solari Credit", ID_TEXT)}, "solarisWallet", "Solari Credit"),
                 ("Solari balance, as a number", {"currency": row("Solari Credit", ID_NUMBER)}, "solarisWallet", "Solari Credit"),
                 ("House balance", {"currency": row("House Credit", ID_TEXT)}, "houseCredit", "House Credit"),
                 ("another currency", {"currency": row("Scrip", ID_NUMBER)}, None, "Scrip"))
        baseline = self.wallet()
        for what, change, field, label in cases:
            with self.subTest(what):
                status = self.wallet(**change)
                self.assertEqual(build_hosted.forbidden_keys(status), [])
                self.assertNotIn(ID_TEXT, json.dumps(status))
                gone = {k for k in baseline if k not in status}
                self.assertEqual(gone, {field} if field else set())  # that one field, nothing else
                for key in status:
                    if key not in ("observedAt", "currencies"):
                        self.assertEqual(status[key], baseline[key], key)
                kept = [r["label"] for r in status["currencies"]]
                self.assertEqual(kept, [l for l in ("Solari Credit", "House Credit", "Scrip") if l != label])

    def exchange(self, rows=None, stats=None, buyback=None, total=None):
        """(exchangeStats, exchangeOverview, marketBot) as the collector reads them from a console that says what the arguments say."""
        if rows is not None:
            patched(self, fake_console, "exchange_rows", lambda count: rows)
        if stats is not None:
            patched(self, fake_console, "EXCHANGE_STATS", dict(STATS, **stats))
        if buyback is not None:
            inner = dict(BUYBACK["buyback"], **buyback)
            patched(self, fake_console, "EXCHANGE_BUYBACK", dict(BUYBACK, buyback=inner))
        if total is not None:
            self.fake.override["/api/exchange/items"] = (200, {"capabilities": {"exchange": True}, "rows": rows or ROWS(3),
                                                              "totalItems": total, "totalCount": total, "categories": []})
        console = self.console()
        return console_api._exchange_stats(console), console_api._exchange_items(console), console_api._market_bot(console)

    def test_the_exchange_as_the_console_sends_it_is_all_there(self):
        stats, items, bot = self.exchange()
        self.assertEqual(stats, {"totalListings": 40, "playerListings": 31, "botListings": 9, "uniqueItems": 3})
        self.assertEqual([(i["displayName"], i["lowestPrice"]) for i in items["items"]], [("Item 0", 10), ("Item 1", 11), ("Item 2", 12)])
        self.assertEqual((bot["buybackPercent"], bot["maxBuys"]), (60, 25))

    def test_an_item_figure_in_the_range_of_platform_ids_is_left_out_and_the_item_and_the_others_stay(self):
        for csv_key, our_key in (("lowest_price", "lowestPrice"), ("total_stock", "totalUnits"), ("listing_count", "listingCount"),
                                 ("quality_level", "qualityLevel")):
            for value in (ID_NUMBER, ID_TEXT):
                with self.subTest(csv_key, value=type(value).__name__):
                    rows = ROWS(3)
                    rows[1][csv_key] = value
                    stats, items, bot = self.exchange(rows=rows)
                    self.assertEqual(build_hosted.forbidden_keys(items), [])
                    self.assertNotIn(ID_TEXT, json.dumps(items))
                    self.assertEqual([i["displayName"] for i in items["items"]], ["Item 0", "Item 1", "Item 2"])  # the item stays
                    self.assertNotIn(our_key, items["items"][1])
                    self.assertIn(our_key, items["items"][0])
                    self.assertIn(our_key, items["items"][2])
                    self.assertEqual(len(items["items"][1]), len(items["items"][0]) - 1)  # and only that field of it is lost

    def test_the_total_and_the_counts_and_the_buyback_figures_in_the_range_are_left_out(self):
        stats, items, bot = self.exchange(total=ID_TEXT)
        self.assertEqual(items["itemsTotal"], 3)  # the number of items read, as when the console gives none
        self.assertNotIn(ID_TEXT, json.dumps(items))
        for key in ("totalListings", "playerListings", "botListings", "uniqueItems"):
            with self.subTest(key):
                stats, _, _ = self.exchange(stats={key: ID_NUMBER})
                self.assertNotIn(key, stats)
                self.assertEqual(len(stats), 3)
                self.assertEqual(build_hosted.forbidden_keys(stats), [])
        for key in ("buybackPercent", "maxBuys"):
            with self.subTest(key):
                _, _, bot = self.exchange(buyback={key: ID_TEXT})
                self.assertNotIn(key, bot)
                self.assertEqual(bot["buybackPriceBasis"], "lowest_price")
                self.assertEqual(build_hosted.forbidden_keys(bot), [])

    def test_no_plain_number_helper_call_is_left_in_the_collector_but_the_amount_helper_s_own(self):
        """Issue 360: every number the collector copies goes through _amount, so one in the range of platform ids (or a negative or longer
        one holding the id shape) leaves its field out and never stops the dataset. A new field read with _num would bring the gap back."""
        with open(os.path.join(HERE, "..", "tools", "console_api.py"), encoding="utf-8") as f:
            source = f.read()
        calls = [line.strip() for line in source.splitlines() if "_num(" in line and not line.lstrip().startswith(("#", "def _num", '"""'))]
        # the amount helper's own call, and the one place that asks whether a figure existed before it was dropped (a cargo stack's grade)
        self.assertEqual(calls, ['if quantity is None or quantity < 0 or (grade is None and _num(slot.get("qualityLevel")) is not None):',
                                 "n = _num(value)"])

    def test_the_landsraad_goal_and_progress_and_the_other_server_figures_in_the_range_are_left_out(self):
        board = copy.deepcopy(fake_console.LANDSRAAD)
        for value, other in ((ID_NUMBER, -ID_NUMBER), (ID_TEXT, "-" + ID_TEXT), (ID_TEXT + "0", int(ID_TEXT + "0000"))):
            board["tasks"][0].update(goal_amount=value, faction_progress=other, board_index=value)
            board["tasks"][1].update(goal_amount=other, faction_progress=value)
            board["rewards"][0].update(threshold=value, amount=other)
            with self.subTest(value=value), mock.patch.object(fake_console, "LANDSRAAD", board):
                data = console_api._landsraad(self.console())
                # the board's own key names (task_id, template_id) are for the carried copy to scrub; what is checked here is the figures
                self.assertEqual([f for f in build_hosted.forbidden_keys(data) if "shaped" in f], [])
                self.assertNotIn(ID_TEXT, json.dumps(data))
                first, second = data["tasks"]
                self.assertEqual((first["display_name"], second["display_name"]), ("Lindaren", "Atrea"))  # the houses stay
                for key in ("goal_amount", "faction_progress", "board_index"):
                    self.assertIsNone(first[key], key)
                self.assertEqual((second["goal_amount"], second["faction_progress"]), (None, None))
                self.assertEqual((data["rewards"][0]["threshold"], data["rewards"][0]["amount"]), (None, None))
                self.assertEqual((data["rewards"][1]["threshold"], data["rewards"][1]["amount"]), (250, 5))

    def test_a_character_number_in_the_range_is_left_out_too(self):
        baseline = self.wallet()
        for value in (ID_TEXT, -ID_NUMBER, ID_TEXT + "0"):
            with self.subTest(value=value):
                status = self.wallet(progression=lambda a: a.update(xp=value, level=value),
                                     vitals=lambda a: a.update(currentHealth=value, frostbiteThresholds=[value, 0.7]),
                                     intel=lambda a: a.update(intel=value))
                self.assertEqual(build_hosted.forbidden_keys(status), [])
                for key in ("xp", "level", "health", "frostbiteThresholds", "intel"):
                    self.assertNotIn(key, status)
                    self.assertIn(key, baseline)
                self.assertEqual((status["maxHealth"], status["unspentSkillPoints"], status["maxIntel"]), (260, 6, 2779))

    def test_a_dropped_items_total_does_not_remove_the_key_from_the_finished_dataset(self):
        """The portal's market view always writes the itemsTotal key (null, "not reported", when the collector left the total out of a list
        cut at 250 items; issue 360), so a refresh whose total was dropped has the same key paths as the file it replaces and is never
        taken for a poorer one."""
        import build_portal
        self.fake.override["/api/exchange/items"] = (200, {"capabilities": {"exchange": True}, "rows": ROWS(50), "totalItems": ID_TEXT,
                                                          "totalCount": ID_TEXT, "categories": []})
        self.fake.exchange_items = 250
        overview = console_api._exchange_items(self.console())
        self.assertNotIn("itemsTotal", overview)
        view = build_portal.market_view({"exchangeOverview": overview})
        self.assertIn("itemsTotal", view)

    def test_a_hold_with_a_dropped_grade_is_not_reported_never_filed_under_grade_0(self):
        """A figure that was dropped must not turn into another value: a quality level in the range of platform ids leaves the whole hold
        out (like a dropped quantity), where it used to be read as grade 0 and added to the grade-0 stack."""
        class Stub:
            def __init__(self, slots):
                self.slots = slots

            def get(self, path, params=None):
                return 200, {"supported": True, "found": True, "slots": self.slots, "maxSlots": 10}

        slot = {"templateId": "Oil", "quantity": 2}
        self.assertEqual(console_api.vehicle_cargo(Stub([dict(slot, qualityLevel=1)]), "7")["items"][0]["qualityLevel"], 1)
        self.assertEqual(console_api.vehicle_cargo(Stub([dict(slot, qualityLevel="junk")]), "7")["items"][0]["qualityLevel"], 0)  # not a number: as before
        for value in (ID_NUMBER, ID_TEXT, -ID_NUMBER):
            with self.subTest(value=value):
                self.assertIsNone(console_api.vehicle_cargo(Stub([dict(slot, qualityLevel=value)]), "7"))

    def test_a_later_solari_row_is_not_taken_in_place_of_one_whose_balance_was_left_out(self):
        """Issue 360: the first Solari row decides; the progress line says why it has no figure, not that no row was found."""
        def edit(answer):
            answer["rows"][0]["balance"] = ID_TEXT
            answer["rows"].append({"label": "Solari Reserve", "balance": 42})
        said = []
        with mock.patch.dict(fake_console.PLAYER_ROUTES, {"currency": self.edited("currency", edit)}):
            status = console_api.player_status(self.console(), "Tester", said.append)
        self.assertNotIn("solarisWallet", status)
        self.assertEqual([r["label"] for r in status["currencies"]], ["House Credit", "Scrip", "Solari Reserve"])  # the row is still listed
        (line,) = [t for t in said if "Wallet" in t]
        self.assertIn("left out", line)
        self.assertNotIn("no Solari row found", line)

    def test_the_progress_line_still_says_when_there_is_no_solari_row(self):
        def edit(answer):
            answer["rows"] = [r for r in answer["rows"] if "solari" not in r["label"].casefold()]
        said = []
        with mock.patch.dict(fake_console.PLAYER_ROUTES, {"currency": self.edited("currency", edit)}):
            status = console_api.player_status(self.console(), "Tester", said.append)
        self.assertNotIn("solarisWallet", status)
        self.assertTrue([t for t in said if "no Solari row found" in t])

    def edited(self, route, edit):
        answer = copy.deepcopy(fake_console.PLAYER_ROUTES[route])
        edit(answer)
        return answer

    def test_an_exchange_list_cut_at_250_items_with_a_dropped_total_reports_no_total(self):
        """Issue 360: the number of items read (250) would understate the exchange, so the total is left out; a list read to its end keeps it."""
        self.fake.exchange_items = 260
        console = self.console()
        items = console_api._exchange_items(console)
        self.assertEqual((len(items["items"]), items["itemsTotal"]), (250, 260))  # the console's own total, as before
        self.fake.override["/api/exchange/items"] = (200, {"capabilities": {"exchange": True}, "rows": ROWS(50), "totalItems": ID_TEXT,
                                                          "totalCount": ID_TEXT, "categories": []})
        items = console_api._exchange_items(self.console())
        self.assertEqual(len(items["items"]), 250)
        self.assertNotIn("itemsTotal", items)
        self.assertNotIn(ID_TEXT, json.dumps(items))
        self.fake.override["/api/exchange/items"] = (200, {"capabilities": {"exchange": True}, "rows": ROWS(7), "totalItems": ID_TEXT,
                                                          "totalCount": ID_TEXT, "categories": []})
        self.assertEqual(console_api._exchange_items(self.console())["itemsTotal"], 7)  # read to its end: the number read is the total


class RemainingNumbers(unittest.TestCase):
    """Issue 360, the four numbered points: the figures still read as plain numbers, the wallet fallback, the exchange total and the
    Partition fallback."""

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


class Collector(unittest.TestCase):
    """The real collector against the stand-in console: every such number at once is still a dataset, built from what is left."""

    def test_every_wallet_figure_and_exchange_figure_in_the_range_at_once_still_builds_the_dataset(self):
        rig = Rig(self)
        routes = copy.deepcopy(fake_console.PLAYER_ROUTES)
        routes["solaris-coin"]["total"] = ID_NUMBER
        routes["processed-ice"]["total"] = ID_TEXT
        for row in routes["currency"]["rows"]:
            row["balance"] = ID_TEXT
        patch = mock.patch.dict(fake_console.PLAYER_ROUTES, routes)
        patch.start()
        self.addCleanup(patch.stop)
        rows = ROWS(3)
        for row in rows:
            row.update(lowest_price=ID_NUMBER, total_stock=ID_TEXT, listing_count=ID_NUMBER, quality_level=ID_TEXT)
        patched(self, fake_console, "exchange_rows", lambda count: rows)
        patched(self, fake_console, "EXCHANGE_STATS", dict(STATS, totalListings=ID_NUMBER, uniqueItems=ID_TEXT))
        inner = dict(BUYBACK["buyback"], buybackPercent=ID_NUMBER, maxBuys=ID_TEXT)
        patched(self, fake_console, "EXCHANGE_BUYBACK", dict(BUYBACK, buyback=inner))
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual((counts["built"], counts["dropped"]), (1, 0), rig.logbuf.getvalue())
        self.assertNotIn("unbuildable", rig.logbuf.getvalue())
        (row,) = rig.rows()
        with open(os.path.join(rig.datasets, row["dataset"]), encoding="utf-8") as f:
            text = f.read()
        data = json.loads(text)
        self.assertEqual(build_hosted.forbidden_keys(data), [])
        self.assertNotIn(ID_TEXT, text)
        self.assertEqual(data["player"]["storage"]["bases"][0]["containers"][0]["items"][0]["item"], "OilAaa")  # the rest is there


if __name__ == "__main__":
    unittest.main()
