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
