"""A refresh never replaces a dataset with a poorer one on the first tries, whatever the reason (issue 328).

The comparison with the old file used to run only after a counted console failure. An optional read that the console answers with a refusal or
"not available", and a failed read that is the same for every player (the market, the Landsraad), leave a part out without any failure being
counted, so the new file lacked that part and carried a fresh time. Every refresh is now compared; a file that shows less is kept out for two
passes and taken on the third. Every Steam id is built from parts so that no public-safety scan reads it as real.
"""
import json, os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import hosted_collector  # noqa: E402
from test_hosted_collector import AGE, SID_A, Rig, tab, vehicle_row, base_row  # noqa: E402


def text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class RefreshNeverPoorer(unittest.TestCase):
    def refreshed_rig(self):
        rig = Rig(self, refresh_hours=24)
        rig.ask(SID_A)
        rig.run()
        (row,) = rig.rows()
        path = os.path.join(rig.datasets, row["dataset"])
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        return rig, path, text(path)

    def one_pass(self, rig):
        """The player opens the page again: one pass that asks for a refresh. Returns how many datasets were rebuilt."""
        rig.ask(SID_A)
        refreshed = rig.run()["refreshed"]
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        return refreshed

    def skips(self, rig):
        return [t.split("why=")[1] for t in rig.logbuf.getvalue().splitlines() if "event=refresh-skipped" in t]

    def check_kept_twice_then_taken(self, rig, path, complete, gone):
        """Two passes keep the complete file; the third takes the poorer one (the part may really be gone)."""
        for n in range(hosted_collector.MAX_BLIPS - 1):
            self.assertEqual(self.one_pass(rig), 0, rig.logbuf.getvalue())
            self.assertEqual(text(path), complete, "pass %d replaced the file" % (n + 1))
        self.assertEqual(self.skips(rig), ["Poorer"] * (hosted_collector.MAX_BLIPS - 1))
        self.assertEqual(self.one_pass(rig), 1, rig.logbuf.getvalue())
        self.assertNotEqual(text(path), complete)
        self.assertNotIn(gone, text(path))
        self.assertEqual(rig.logbuf.getvalue().count("event=built-poorer"), 1)
        self.assertEqual(rig.collector.shrunk, {})  # the count is gone with the replacement

    def test_an_optional_part_the_console_refuses_keeps_the_old_file_for_two_passes(self):
        rig, path, complete = self.refreshed_rig()
        self.assertIn("coldLevel", complete)
        rig.fake.override["/api/players/101/vitals"] = (403, {})  # a refusal: no server error, nothing counted as a failure
        self.check_kept_twice_then_taken(rig, path, complete, "coldLevel")

    def test_an_optional_part_the_console_says_is_not_available_keeps_the_old_file_too(self):
        rig, path, complete = self.refreshed_rig()
        self.assertIn("maxIntel", complete)
        rig.fake.override["/api/players/101/intel"] = (404, {})
        self.check_kept_twice_then_taken(rig, path, complete, "maxIntel")

    def test_a_failed_server_wide_read_keeps_the_old_file_for_two_passes(self):
        for route, gone in (("/api/admin/landsraad/terms", "activeDecree"), ("/api/exchange/items", "lowest"), ("/api/exchange/market", "maxBuys"),
                            ("/api/admin/landsraad", "contributionsKnown")):
            with self.subTest(route):
                rig, path, complete = self.refreshed_rig()
                self.assertIn(gone, complete)
                rig.fake.override[route] = (503, {})  # counted as a server-wide failure, never as the player's
                self.assertEqual(self.one_pass(rig), 0, rig.logbuf.getvalue())
                self.assertEqual(text(path), complete)
                self.assertEqual(self.skips(rig), ["Poorer"])

    def test_the_count_starts_again_when_a_refresh_is_complete(self):
        rig, path, complete = self.refreshed_rig()
        rig.fake.override["/api/players/101/vitals"] = (403, {})
        for _ in range(hosted_collector.MAX_BLIPS - 1):
            self.assertEqual(self.one_pass(rig), 0)
        del rig.fake.override["/api/players/101/vitals"]  # the console is well again
        self.assertEqual(self.one_pass(rig), 1)
        self.assertIn("coldLevel", text(path))
        self.assertEqual(rig.collector.shrunk, {})
        rig.fake.override["/api/players/101/vitals"] = (403, {})  # and a new loss is a first one again
        self.assertEqual(self.one_pass(rig), 0)
        self.assertIn("coldLevel", text(path))

    def test_a_player_who_lost_something_is_refreshed_at_once(self):
        """A vehicle sold or a base gone is the player's own change: fewer rows are not a poorer file."""
        rig = Rig(self, refresh_hours=24)
        rig.fake.actor_tabs["101"] = tab("101", "Aaa", [base_row(5, "BaseAaa")], [vehicle_row("VehAaa"), vehicle_row("VehZzz")], guild="Example Guild")
        rig.ask(SID_A)
        rig.run()
        (row,) = rig.rows()
        path = os.path.join(rig.datasets, row["dataset"])
        self.assertEqual(len(json.loads(text(path))["player"]["vehicles"]), 2)
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        rig.fake.actor_tabs["101"] = tab("101", "Aaa", [base_row(5, "BaseAaa")], [vehicle_row("VehAaa")], guild="Example Guild")
        self.assertEqual(self.one_pass(rig), 1, rig.logbuf.getvalue())
        self.assertEqual(len(json.loads(text(path))["player"]["vehicles"]), 1)
        self.assertEqual(self.skips(rig), [])

    def test_a_placeholder_or_a_damaged_old_file_is_replaced_at_once(self):
        for content in ("{}", "not json", '{"player": 3}'):
            with self.subTest(content):
                rig, path, complete = self.refreshed_rig()
                with open(path, "w", encoding="utf-8") as f:
                    f.write(content)
                self.assertEqual(self.one_pass(rig), 1, rig.logbuf.getvalue())
                self.assertIn("coldLevel", text(path))

    def test_a_dataset_the_collector_forgets_leaves_no_count_behind(self):
        rig, path, complete = self.refreshed_rig()
        rig.fake.override["/api/players/101/vitals"] = (403, {})
        self.one_pass(rig)
        (token,) = rig.collector.shrunk
        rig.collector.forget(token)
        self.assertEqual(rig.collector.shrunk, {})


class AcrossRestarts(unittest.TestCase):
    def new_process(self, rig):
        """A collector as a new process makes one: the old one's lock is released, its state is read from the work folder."""
        if rig.collector.lock_fd is not None:
            os.close(rig.collector.lock_fd)
            rig.collector.lock_fd = None
        collector = hosted_collector.build_collector(rig.args, log=hosted_collector.Log(rig.logbuf), find=lambda: AGE,
                                                     sleep=rig.sleeps.append, clock=lambda: rig.now)
        rig.collector = collector  # the rig's own cleanup closes the lock of whichever collector is the last
        return collector

    def test_the_count_survives_a_restart_so_a_collector_that_is_restarted_often_still_takes_the_file_on_the_third_pass(self):
        rig = Rig(self, refresh_hours=24)
        rig.ask(SID_A)
        rig.run()
        (row,) = rig.rows()
        path = os.path.join(rig.datasets, row["dataset"])
        complete = text(path)
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        rig.fake.override["/api/players/101/vitals"] = (403, {})
        for n in range(hosted_collector.MAX_BLIPS - 1):
            rig.ask(SID_A)
            self.assertEqual(rig.run()["refreshed"], 0, rig.logbuf.getvalue())
            rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
            self.assertEqual(text(path), complete)
            with open(os.path.join(rig.workdir, hosted_collector.STATE_FILE), encoding="utf-8") as f:
                self.assertEqual(list(json.load(f)["shrunk"].values()), [n + 1])
            self.new_process(rig)  # a deploy
            self.assertEqual([v[0] for v in rig.collector.shrunk.values()], [n + 1])
        rig.ask(SID_A)
        self.assertEqual(rig.run()["refreshed"], 1, rig.logbuf.getvalue())
        self.assertNotIn("coldLevel", text(path))
        with open(os.path.join(rig.workdir, hosted_collector.STATE_FILE), encoding="utf-8") as f:
            self.assertNotIn("shrunk", json.load(f))  # nothing left to count

    def test_a_state_file_with_a_wrong_count_is_ignored_for_that_entry_only(self):
        rig = Rig(self, refresh_hours=24)
        rig.ask(SID_A)
        rig.run()
        token = next(iter(rig.collector.built))
        state = os.path.join(rig.workdir, hosted_collector.STATE_FILE)
        with open(state, encoding="utf-8") as f:
            value = json.load(f)
        for bad in ("x", -1, 0, 99, [1]):
            value["shrunk"] = {token: bad, "0" * 32 + ".json": 1}
            with open(state, "w", encoding="utf-8") as f:
                json.dump(value, f)
            self.assertEqual(self.new_process(rig).shrunk, {}, bad)
            self.assertEqual(len(rig.collector.built), 1)


class DegradedAndServerWide(unittest.TestCase):
    def test_the_third_try_of_a_failing_optional_part_is_also_held_back_for_a_failed_server_wide_read(self):
        """no_poorer, the degraded path's own check, does not see a market or Landsraad that is gone; shows_less does."""
        rig = Rig(self, refresh_hours=24)
        rig.ask(SID_A)
        rig.run()
        (row,) = rig.rows()
        path = os.path.join(rig.datasets, row["dataset"])
        complete = text(path)
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        rig.fake.override["/api/exchange/items"] = (503, {})
        real = hosted_collector.Collector.build_dataset

        def degraded(self, *args, **kwargs):
            result = real(self, *args, **kwargs)
            self.degraded_taken = True  # as if the third try had left out an optional part that keeps failing
            return result

        hosted_collector.Collector.build_dataset = degraded
        try:
            rig.ask(SID_A)
            self.assertEqual(rig.run()["refreshed"], 0, rig.logbuf.getvalue())
        finally:
            hosted_collector.Collector.build_dataset = real
        self.assertEqual(text(path), complete)
        self.assertIn("why=Poorer", rig.logbuf.getvalue())


class ShowsLess(unittest.TestCase):
    """The comparison itself, on small datasets."""

    def compare(self, old, new):
        rig = Rig(self)
        collector = rig.start()
        path = os.path.join(rig.work, "old.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(old, f)
        return collector.shows_less(json.dumps(new).encode("utf-8"), path)

    def test_a_key_that_is_gone_is_less_and_a_new_key_is_not(self):
        old = {"player": {"overview": {"a": 1, "b": 2}}}
        self.assertTrue(self.compare(old, {"player": {"overview": {"a": 1}}}))
        self.assertFalse(self.compare(old, {"player": {"overview": {"a": 5, "b": 6, "c": 7}}}))
        self.assertFalse(self.compare(old, old))

    def test_a_section_that_is_gone_is_less_even_when_it_was_a_list(self):
        old = {"player": {"vehicles": [{"x": 1}], "overview": {}}}
        self.assertTrue(self.compare(old, {"player": {"overview": {}}}))

    def test_fewer_rows_are_not_less_but_a_key_that_fewer_rows_carry_is(self):
        old = {"player": {"vehicles": [{"x": 1, "cargo": 2}, {"x": 1, "cargo": 3}]}}
        self.assertFalse(self.compare(old, {"player": {"vehicles": [{"x": 1, "cargo": 2}]}}))  # one vehicle sold
        self.assertFalse(self.compare(old, {"player": {"vehicles": []}}))  # all sold
        self.assertTrue(self.compare(old, {"player": {"vehicles": [{"x": 1, "cargo": 2}, {"x": 1}]}}))  # one cargo read failed
        self.assertTrue(self.compare(old, {"player": {"vehicles": [{"x": 1}]}}))  # one sold, and the other one's cargo read failed

    def test_a_list_that_is_empty_is_a_failed_read_only_in_the_parts_every_player_shares(self):
        old = {"player": {"inventory": [{"name": "a"}], "market": {"items": [{"name": "a"}]}}}
        self.assertFalse(self.compare(old, {"player": {"inventory": [], "market": {"items": [{"name": "b"}]}}}))  # an emptied bag
        self.assertTrue(self.compare(old, {"player": {"inventory": [{"name": "a"}], "market": {"items": []}}}))  # a market that read as empty

    def test_a_row_key_of_a_list_other_than_vehicles_and_bases_is_never_less(self):
        old = {"player": {"inventory": [{"name": "a", "quality": 1}, {"name": "b"}]}}
        self.assertFalse(self.compare(old, {"player": {"inventory": [{"name": "a"}, {"name": "b", "quality": 2}]}}))
        self.assertFalse(self.compare(old, {"player": {"inventory": [{"name": "a"}, {"name": "b"}]}}))  # the one item that carried it was swapped
        self.assertTrue(self.compare(old, {"player": {}}))  # but the list itself gone is less

    def test_only_the_parts_every_player_shares_are_strict_not_names_that_start_like_them(self):
        old = {"player": {"marketplace": [{"a": 1}], "x": 1}, "serverInfo": [{"a": 1}]}
        self.assertFalse(self.compare(old, {"player": {"marketplace": [], "x": 1}, "serverInfo": []}))

    def test_a_file_that_is_not_a_dataset_is_never_better_than_a_new_one(self):
        for old in ({}, {"player": 3}, [], "x"):
            self.assertFalse(self.compare(old, {"player": {"a": 1}}))


if __name__ == "__main__":
    unittest.main()
