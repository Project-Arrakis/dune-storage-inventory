"""A failed look read never holds back a refresh, and every way the read can fail leaves one fixed line (issue 399).

The look read (tools/look_reader.py) is optional: when it fails the tab says "Not reported". Before this change the collector's comparison with the
old file (shows_less) counted a lost `/player/look` as the new file showing less, so a database that was down held back the refresh of the player's
inventory, bases and vehicles for the first passes, with only "Poorer" in the log. And the failures left no trace: the progress hook of the tab
reads was a no-op, the reader's counters were never read, psql's several kinds of failure all said "not answering", a rest said it again after each
trial read, and the allow-list dropped items without a word. Every line stays a fixed sentence (no host, path, name or number of a character).
"""
import json, os, subprocess, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import hosted_collector, look_reader  # noqa: E402
from test_hosted_collector import Rig, SID_A  # noqa: E402
from test_look_reader import ANSWER, Done, Fixture  # noqa: E402


def text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class LookNeverShowsLess(unittest.TestCase):
    """The comparison itself, on small datasets."""

    def compare(self, old, new):
        rig = Rig(self)
        collector = rig.start()
        path = os.path.join(rig.work, "old.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(old, f)
        return collector, path, json.dumps(new).encode("utf-8")

    LOOK = {"helmetShown": True, "eyesOfIbad": False, "observedAt": "2026-12-10T00:00:00+00:00",
            "items": [{"item": "Light_Helmet", "kind": "worn", "slot": 0, "variant": "B1C3_Helmet_Sabotage", "swatch": "Sardaukar Global"}]}

    def test_a_new_file_without_the_look_is_not_less_and_is_no_poorer(self):
        old = {"player": {"overview": {"a": 1}, "look": self.LOOK, "vehicles": [{"x": 1}]}}
        new = {"player": {"overview": {"a": 2}, "vehicles": [{"x": 1}]}}
        collector, path, body = self.compare(old, new)
        self.assertFalse(collector.shows_less(body, path))
        self.assertTrue(collector.no_poorer(body.decode(), path))  # the degraded path's own check agrees

    def test_a_look_with_fewer_keys_than_before_is_not_less_either(self):
        old = {"player": {"overview": {"a": 1}, "look": self.LOOK}}
        new = {"player": {"overview": {"a": 1}, "look": {"helmetShown": None, "eyesOfIbad": None, "items": []}}}
        collector, path, body = self.compare(old, new)
        self.assertFalse(collector.shows_less(body, path))

    def test_everything_else_that_is_lost_still_counts_with_or_without_the_look(self):
        old = {"player": {"overview": {"a": 1, "b": 2}, "look": self.LOOK, "market": {"items": [{"n": 1}]}, "vehicles": [{"x": 1, "cargo": 2}]}}
        for lost in ({"overview": {"a": 1}, "market": {"items": [{"n": 1}]}, "vehicles": [{"x": 1, "cargo": 2}]},   # a key of the overview
                     {"overview": {"a": 1, "b": 2}, "market": {"items": []}, "vehicles": [{"x": 1, "cargo": 2}]},   # a market that read empty
                     {"overview": {"a": 1, "b": 2}, "market": {"items": [{"n": 1}]}, "vehicles": [{"x": 1}]}):      # a vehicle's cargo
            for with_look in (False, True):
                player = dict(lost, **({"look": self.LOOK} if with_look else {}))
                collector, path, body = self.compare(old, {"player": player})
                self.assertTrue(collector.shows_less(body, path), (lost, with_look))

    def test_only_the_look_is_exempt_not_a_part_that_starts_like_it(self):
        old = {"player": {"overview": {}, "lookbook": [{"a": 1}], "x": 1}}
        collector, path, body = self.compare(old, {"player": {"overview": {}, "x": 1}})
        self.assertTrue(collector.shows_less(body, path))


class RefreshWithoutLook(Fixture, unittest.TestCase):
    """Through a real collector pass: the look database goes away between two refreshes and the rest of the player's data is still refreshed."""

    def setUp(self):
        self.make()
        self.rig = Rig(self, look_db=self.write(), refresh_hours=24)
        self.rig.fake.account_ids = {"101": "2377"}  # the search row names the account, as the real console's does
        self.collector = self.rig.start()
        self.state = [Done(ANSWER)]
        self.collector.look.runner = lambda cmd, **kw: self.state[0]

    def build(self):
        self.rig.ask(SID_A)
        self.rig.run()
        (row,) = self.rig.rows()
        path = os.path.join(self.rig.datasets, row["dataset"])
        self.assertIn('"look"', text(path), self.rig.logbuf.getvalue())
        return path

    def refresh(self):
        self.rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        self.rig.ask(SID_A)
        return self.rig.run()["refreshed"]

    def test_a_database_that_is_down_does_not_hold_back_the_refresh_and_the_file_is_written_at_once(self):
        path = self.build()
        before = text(path)
        self.state[0] = Done(b"", 2)  # psql cannot connect
        self.assertEqual(self.refresh(), 1, self.rig.logbuf.getvalue())
        self.assertNotEqual(text(path), before)
        self.assertNotIn('"look"', text(path))
        self.assertNotIn("why=Poorer", self.rig.logbuf.getvalue())
        self.assertEqual(self.collector.shrunk, {})

    def test_a_refusing_reader_and_an_odd_answer_do_not_hold_it_back_either(self):
        for answer in (Done(b"", 3), Done(b"nonsense")):
            with self.subTest(answer.returncode):
                path = self.build() if not self.rig.rows() else os.path.join(self.rig.datasets, self.rig.rows()[0]["dataset"])
                self.state[0] = answer
                self.assertEqual(self.refresh(), 1, self.rig.logbuf.getvalue())
                self.assertNotIn("why=Poorer", self.rig.logbuf.getvalue())
                self.assertNotIn('"look"', text(path))
                self.state[0] = Done(ANSWER)
                self.assertEqual(self.refresh(), 1)  # the database is back: the look is back with the next refresh
                self.assertIn('"look"', text(path))

    def test_a_lost_server_wide_read_is_still_held_back_when_the_look_is_lost_too(self):
        path = self.build()
        before = text(path)
        self.state[0] = Done(b"", 2)
        self.rig.fake.override["/api/exchange/items"] = (503, {})
        self.assertEqual(self.refresh(), 0, self.rig.logbuf.getvalue())
        self.assertEqual(text(path), before)
        self.assertIn("why=Poorer", self.rig.logbuf.getvalue())


class LookLeavesATrace(Fixture, unittest.TestCase):
    def setUp(self):
        self.make()
        self.rig = Rig(self, look_db=self.write())
        self.rig.fake.account_ids = {"101": "2377"}
        self.collector = self.rig.start()

    def look_lines(self):
        return [line for line in self.rig.logbuf.getvalue().splitlines() if "event=look-read" in line]

    def check_fixed(self, line):
        self.assertRegex(line, hosted_collector.Log.LINE.pattern)
        for private in ("db.example.test", self.dir.name, "portal_look_reader", "2377", "Aaa"):
            self.assertNotIn(private, line)

    def test_a_pass_where_a_look_read_failed_says_so_in_one_line_with_counts_only(self):
        self.collector.look.runner = lambda cmd, **kw: Done(b"", 3)  # answered but refused: one character's own data, not a rest
        self.rig.ask(SID_A)
        self.rig.run()
        (line,) = self.look_lines()
        self.assertTrue(line.endswith("missed=1 failed=1 rested=0 unasked=0"), line)
        self.check_fixed(line)

    def test_a_pass_where_the_reader_was_resting_says_how_many_it_did_not_ask(self):
        self.collector.look.runner = lambda cmd, **kw: Done(b"", 2)
        for _ in range(look_reader.BREAK_AFTER):
            self.collector.look(2377, 501)  # three failed reads: it rests
        self.rig.ask(SID_A)
        self.rig.run()
        (line,) = self.look_lines()
        self.assertTrue(line.endswith("missed=1 failed=0 rested=1 unasked=0"), line)
        self.check_fixed(line)

    def test_a_pass_with_good_look_reads_and_a_collector_without_a_reader_say_nothing(self):
        self.collector.look.runner = lambda cmd, **kw: Done(ANSWER)
        self.rig.ask(SID_A)
        self.rig.run()
        self.assertEqual(self.look_lines(), [])
        plain = Rig(self)
        plain.ask(SID_A)
        plain.run()
        self.assertNotIn("look-read", plain.logbuf.getvalue())

    def test_the_failures_of_one_character_among_players_that_read_fine_are_counted_not_lost(self):
        """Two players, one pass: the one whose read is refused every time shows in the pass line while the other reads well."""
        self.rig.fake.account_ids = {"101": "2377", "102": "2378"}
        replies = {"2377": Done(ANSWER), "2378": Done(b"", 3)}
        self.collector.look.runner = lambda cmd, **kw: replies[next(a.split("=")[1] for a in cmd if a.startswith("acct="))]
        from test_hosted_collector import SID_B
        self.rig.ask(SID_A, SID_B)
        self.rig.run()
        (line,) = self.look_lines()
        self.assertTrue(line.endswith("missed=1 failed=1 rested=0 unasked=0"), line)


class ReaderSaysWhy(Fixture, unittest.TestCase):
    def setUp(self):
        self.make()

    def reader(self, runner, **kw):
        return look_reader.Reader(look_reader.load_config(self.write()), runner=runner, **kw)

    def rest_with(self, runner):
        said = []
        r = self.reader(runner, log=said.append)
        for _ in range(look_reader.BREAK_AFTER + 2):
            r(1, 2)
        return said

    def test_each_cause_of_not_reaching_the_database_has_its_own_fixed_sentence(self):
        def no_psql(cmd, **kw):
            raise OSError("not found")

        def slow(cmd, **kw):
            raise subprocess.TimeoutExpired("psql", 10)
        self.assertEqual(self.rest_with(no_psql), [look_reader.NO_PSQL])
        self.assertEqual(self.rest_with(lambda cmd, **kw: Done(b"", 2)), [look_reader.NO_CONNECT])
        self.assertEqual(self.rest_with(slow), [look_reader.PAUSED])
        texts = {look_reader.PAUSED, look_reader.NO_PSQL, look_reader.NO_CONNECT}
        self.assertEqual(len(texts), 3)
        for sentence in texts | {look_reader.DROPPED}:
            self.assertRegex(sentence, r"^[ -~]{1,200}$")
            for private in ("db.example.test", self.dir.name, "portal_look_reader", self.pw):
                self.assertNotIn(private, sentence)

    def test_the_trial_read_after_a_rest_does_not_say_it_again(self):
        clock, said = [100.0], []
        r = self.reader(lambda cmd, **kw: Done(b"", 2), log=said.append, clock=lambda: clock[0])
        for _ in range(3):
            r(1, 2)
        for _ in range(4):  # four rests in a row, each ended by one failed trial read
            clock[0] += look_reader.BREAK_FOR + 1
            r(1, 2)
        self.assertEqual(said, [look_reader.NO_CONNECT])
        clock[0] += look_reader.BREAK_FOR + 1
        r.runner = lambda cmd, **kw: Done(ANSWER)
        self.assertIsNotNone(r(1, 2))
        self.assertEqual(said, [look_reader.NO_CONNECT, look_reader.RESUMED])
        r.runner = lambda cmd, **kw: Done(b"", 2)  # a new outage after a good read is a new line
        for _ in range(3):
            r(1, 2)
        self.assertEqual(said[-1], look_reader.NO_CONNECT)
        self.assertEqual(len(said), 3)

    def test_items_the_allow_list_drops_are_counted_and_said_once_until_a_read_without_a_drop(self):
        odd = {"helmetShown": True, "eyesOfIbad": False, "items": [
            {"item": "Light_Helmet", "kind": "worn", "slot": 0, "variant": "Fine_Variant", "swatch": "Fine"},
            {"item": "New Shape!", "kind": "worn", "slot": 1},               # an item id of a shape the list does not know
            {"item": "Light_Top", "kind": "worn", "slot": 2, "variant": "bad variant!", "swatch": None}]}  # a variant it refuses
        said = []
        r = self.reader(lambda cmd, **kw: Done(odd), log=said.append)
        look = r(1, 2)
        self.assertEqual([i["item"] for i in look["items"]], ["Light_Helmet", "Light_Top"])
        self.assertEqual((r.dropped, said), (2, [look_reader.DROPPED]))
        r(1, 2)
        self.assertEqual((r.dropped, said), (4, [look_reader.DROPPED]))  # counted every time, said once
        r.runner = lambda cmd, **kw: Done(ANSWER)
        r(1, 2)
        self.assertEqual(r.dropped, 4)
        r.runner = lambda cmd, **kw: Done(odd)
        r(1, 2)
        self.assertEqual(said, [look_reader.DROPPED, look_reader.DROPPED])  # a read without a drop in between lets it be said again

    def test_shape_still_answers_what_it_always_did_and_shaped_counts_what_it_left_out(self):
        self.assertEqual(look_reader.shape(ANSWER), look_reader.shaped(ANSWER)[0])
        self.assertEqual(look_reader.shaped(ANSWER)[1], 0)
        nothing_applied = {"items": [{"item": "Light_Top", "kind": "worn", "slot": 1, "variant": "", "swatch": None}]}
        self.assertEqual(look_reader.shaped(nothing_applied)[1], 0)  # an empty value is "nothing applied", never a drop
        self.assertEqual(look_reader.shaped({"items": "x"}), (None, 0))
        self.assertEqual(look_reader.shaped("not json"), (None, 0))


if __name__ == "__main__":
    unittest.main()
