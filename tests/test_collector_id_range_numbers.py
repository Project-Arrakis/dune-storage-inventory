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

import build_hosted, console_api, fake_console, hosted_collector  # noqa: E402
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


class QuantityReads(unittest.TestCase):
    """Issue 379: a stack's quantity (and grade) read from a box goes through the amount helper, like every other number. One in the range
    of platform ids leaves that item's row out and the box's total "not reported"; the other items, the other boxes and the dataset stay."""

    def setUp(self):
        self.fake = fake_console.FakeConsole()
        self.addCleanup(self.fake.close)
        self.fake.tabs = True

    def console(self):
        console = console_api.Console(self.fake.url, fake_console.KEY, sleep=lambda seconds: None)
        self.addCleanup(console.close)
        return console

    def patch_box(self, slots, items=None):
        """Box 987601 holds `slots` (the box's own answer) and lists `items` (the base's inventory answer)."""
        for target, value in ((fake_console.SLOTS, {"987601": slots, "987603": fake_console.SLOTS["987603"]}),
                              (fake_console.BOXES, {5: [dict(fake_console.BOXES[5][0], items=items if items is not None else slots)] + fake_console.BOXES[5][1:],
                                                    6: fake_console.BOXES[6]})):
            patch = mock.patch.dict(target, value, clear=True)
            patch.start()
            self.addCleanup(patch.stop)

    def storage(self, **kw):
        feed = console_api.fetch(self.console(), "Tester", **kw)
        self.assertNotIn(ID_TEXT, json.dumps(feed))
        return feed, feed["player"]["storage"]

    def test_the_reader_leaves_an_item_whose_quantity_is_in_the_range_unreported_and_reads_the_rest(self):
        class Stub:
            def __init__(self, slots):
                self.slots = slots

            def get(self, path, params=None):
                return 200, {"supported": True, "found": True, "inventories": [{"slots": self.slots}]}

        low = console_api.STEAM_LOW - 10
        slots = [{"templateId": "Oil", "quantity": ID_NUMBER}, {"templateId": "Oil", "quantity": 4},
                 {"templateId": "Blade", "quantity": 5, "qualityLevel": 2}, {"templateId": "Blade", "quantity": "6", "qualityLevel": "2"},
                 {"templateId": "Rope", "quantity": ID_TEXT}, {"templateId": "Sand", "quantity": -3}, {"templateId": "Salt", "quantity": 1.5},
                 {"templateId": "Ore", "quantity": low}, {"templateId": "Ore", "quantity": 20},  # usable one by one, the sum is in the range
                 {"templateId": "Gem", "quantity": 1, "qualityLevel": ID_TEXT}]
        found = console_api.stacks_by_grade(Stub(slots), "5", "1")
        self.assertEqual(found[("Oil", 0)], [None, 2])
        self.assertEqual(found[("Blade", 2)], [11, 2])
        self.assertEqual([found[(t, 0)] for t in ("Rope", "Sand", "Salt", "Ore")], [[None, 1], [None, 1], [None, 1], [None, 2]])
        self.assertEqual(found[("Gem", None)], [None, 1])  # a grade that is no number: not filed under grade 0, not shown with the number
        self.assertNotIn(ID_TEXT, repr(found))

    def test_a_box_with_one_such_quantity_loses_that_row_and_its_total_only(self):
        for grades in (True, False):
            with self.subTest(grades=grades):
                rows = [{"templateId": "Oil", "quantity": ID_TEXT, "qualityLevel": 0}, {"templateId": "Dust", "quantity": 8, "qualityLevel": 0}]
                self.patch_box(rows)
                feed, storage = self.storage(grades=grades)
                self.assertEqual([r["templateId"] for r in storage["items"]], ["Dust", "Blade"])  # the box's other item and the other base's box stay
                self.assertEqual(storage["items"][0]["quantity"], 8)
                first, empty, third = storage["containers"]
                self.assertEqual((first["itemTypes"], "totalQuantity" in first), (2, False))  # the total is "not reported", never a sum of what is left
                self.assertEqual((third["totalQuantity"], empty["totalQuantity"]), (1, 0))
                self.assertEqual([w for w in feed["warnings"] if "left out because" in w],
                                 ["1 item rows were left out because a quantity or a quality level in the console's answer was not a usable number."])

    def test_a_box_with_a_usable_quantity_is_read_as_before(self):
        feed, storage = self.storage()
        self.assertEqual([(r["templateId"], r["quantity"]) for r in storage["items"]], [("Oil", 12), ("Blade", 1)])
        self.assertEqual([c["totalQuantity"] for c in storage["containers"]], [12, 0, 1])
        self.assertEqual([w for w in feed["warnings"] if "left out because" in w], [])

    def test_the_collector_builds_the_dataset_with_such_a_quantity_in_both_box_readers(self):
        rig = Rig(self)
        patch = mock.patch.dict(fake_console.SLOTS, {"987601": [{"templateId": "OilAaa", "quantity": ID_TEXT, "qualityLevel": 0},
                                                              {"templateId": "DustAaa", "quantity": 8, "qualityLevel": 0}]})
        patch.start()
        self.addCleanup(patch.stop)
        patch = mock.patch.dict(fake_console.BOXES, {5: [{"placeableId": "987601", "name": "BoxAaa", "typeName": "Medium Storage",
                                                         "items": [{"templateId": "OilAaa", "quantity": ID_NUMBER}]}]})
        patch.start()
        self.addCleanup(patch.stop)
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual((counts["built"], counts["dropped"]), (1, 0), rig.logbuf.getvalue())
        (row,) = rig.rows()
        with open(os.path.join(rig.datasets, row["dataset"]), encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn(ID_TEXT, text)
        self.assertEqual(build_hosted.forbidden_keys(json.loads(text)), [])
        (box,) = json.loads(text)["player"]["storage"]["bases"][0]["containers"]
        self.assertEqual([(i["item"], i["quantity"]) for i in box["items"]], [("DustAaa", 8)])

    def test_a_status_answer_with_a_dropped_population_keeps_both_keys_not_reported(self):
        """The refresh-never-poorer check compares key paths: a dropped figure that took its key with it held every dataset for two passes."""
        def info(population):
            self.fake.override["/api/server/status"] = (200, {"data": {"summary": {"title": "T", "overall": "Ready", "population": population}}})
            return console_api._server_info(self.console())

        self.assertEqual(info({"current": 3, "capacity": 40})["status"]["playersOnline"], 3)
        for population in ({"current": ID_NUMBER, "capacity": 40}, {"current": 3, "capacity": ID_TEXT}, {"current": -ID_NUMBER, "capacity": ID_NUMBER},
                           {}):
            with self.subTest(population=population):
                status = info(population)["status"]
                self.assertIn("playersOnline", status)
                self.assertIn("capacity", status)
                self.assertNotIn(ID_TEXT, json.dumps(status))
        status = info({"current": ID_NUMBER, "capacity": 40})["status"]
        self.assertEqual((status["playersOnline"], status["capacity"], status["overall"]), (None, 40, "Ready"))

    def test_a_refresh_whose_population_was_dropped_is_not_held_as_poorer(self):
        rig = Rig(self, refresh_hours=24)
        rig.fake.title = "Example Realm"  # a key that may read the server's status
        rig.ask(SID_A)
        rig.run()
        (row,) = rig.rows()
        path = os.path.join(rig.datasets, row["dataset"])
        with open(path, encoding="utf-8") as f:
            complete = f.read()
        self.assertIn('"playersOnline": 3', complete)
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        rig.fake.override["/api/server/status"] = (200, {"data": {"summary": {"title": "T", "overall": "Ready", "region": "Europe", "mode": "Survival",
                                                                          "population": {"current": ID_NUMBER, "capacity": ID_TEXT},
                                                                          "serverIp": "x"},
                                                           "gameServers": [{"map": "Survival_1", "status": "Ready", "uptime": "2d 4h"}]}})
        rig.ask(SID_A)
        self.assertEqual(rig.run()["refreshed"], 1, rig.logbuf.getvalue())  # taken at once: nothing was lost but the two figures' values
        self.assertNotIn("refresh-skipped", rig.logbuf.getvalue())
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertIn('"playersOnline": null', text)
        self.assertNotIn(ID_TEXT, text)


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
