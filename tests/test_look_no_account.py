"""A character with no account number in its search row is skipped with one fixed line, not in silence (issue 402).

The look read needs the account number of the character's own search row. Without it the read is skipped (a second character of the same
account must never be asked for), and before this change nothing said so: the tab said "Not reported" and an operator could not tell "the read
failed", "the game stores nothing" and "this character was never asked". Now portal_player writes one fixed progress line, and the collector
counts it into the pass line (`unasked=N`). No number or name goes into either.
"""
import os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import console_api, hosted_collector, look_reader  # noqa: E402
from test_hosted_collector import Rig, SID_A  # noqa: E402
from test_look_reader import ANSWER, Done, Fixture, Stub  # noqa: E402


class RowWith(Stub):
    """The one-player console of the look tests, with the search row's account number as given (None: the key is not there)."""

    def __init__(self, account):
        self.account = account

    def get(self, path, params=None):
        status, body = super().get(path, params)
        if path == "/api/players/search":
            row = dict(body["rows"][0])
            row.pop("account_id")
            if self.account is not None:
                row["account_id"] = self.account
            body = {"rows": [row]}
        return status, body


class PortalPlayer(unittest.TestCase):
    def run_with(self, account, look=True, actor_id="501"):
        asked, notes = [], []
        reader = (lambda a, b: asked.append((a, b)) or look_reader.shape(ANSWER)) if look else None
        got = console_api.portal_player(RowWith(account), "Tester", notes.append, actor_id=actor_id, look=reader)
        return got, asked, notes

    def test_no_account_number_skips_the_read_and_says_so_once(self):
        got, asked, notes = self.run_with(None)
        self.assertEqual(asked, [])  # the reader is never called
        self.assertEqual(notes.count(console_api.LOOK_NO_ACCOUNT), 1, notes)
        self.assertNotIn(console_api.LOOK_LEFT_OUT, notes)  # it was not asked, which is not the same as asked and gave nothing
        self.assertNotIn("look", got["player"])

    def test_the_rest_of_the_characters_tabs_are_as_they_were(self):
        with_reader, _, _ = self.run_with(None)
        without, _, notes = self.run_with(None, look=False)
        self.assertEqual(with_reader["player"], without["player"])
        self.assertNotIn(console_api.LOOK_NO_ACCOUNT, notes)  # no reader set up: the read was never wanted

    def test_an_account_number_that_cannot_be_used_is_the_same(self):
        for account in ("", "abc", "1" * 30, 0.5, [1], {"a": 1}, "12 34"):
            with self.subTest(account=account):
                _, asked, notes = self.run_with(account)
                self.assertEqual(asked, [])
                self.assertEqual(notes.count(console_api.LOOK_NO_ACCOUNT), 1, notes)

    def test_a_character_that_is_not_pinned_by_its_actor_number_was_never_wanted(self):
        _, asked, notes = self.run_with(None, actor_id=None)
        self.assertEqual((asked, console_api.LOOK_NO_ACCOUNT in notes), ([], False))

    def test_a_row_with_an_account_number_is_read_and_says_nothing_about_it(self):
        got, asked, notes = self.run_with("2377")
        self.assertEqual(asked, [(2377, 501)])
        self.assertIn("look", got["player"])
        self.assertNotIn(console_api.LOOK_NO_ACCOUNT, notes)

    def test_the_line_is_one_fixed_sentence_with_no_number_or_name(self):
        self.assertRegex(console_api.LOOK_NO_ACCOUNT, r"^[ -~]{1,200}$")
        self.assertNotRegex(console_api.LOOK_NO_ACCOUNT, r"[0-9]")
        self.assertNotEqual(console_api.LOOK_NO_ACCOUNT, console_api.LOOK_LEFT_OUT)


class CollectorPass(Fixture, unittest.TestCase):
    def setUp(self):
        self.make()
        self.rig = Rig(self, look_db=self.write())  # the fake console's search rows carry no account number by default
        self.collector = self.rig.start()
        self.calls = []
        self.collector.look.runner = lambda cmd, **kw: self.calls.append(cmd) or Done(ANSWER)

    def lines(self):
        return [line for line in self.rig.logbuf.getvalue().splitlines() if "event=look-read" in line]

    def test_a_pass_says_how_many_characters_were_never_asked(self):
        self.rig.ask(SID_A)
        self.rig.run()
        self.assertEqual(self.calls, [])  # the database is never called
        (line,) = self.lines()
        self.assertTrue(line.endswith("missed=0 failed=0 rested=0 unasked=1"), line)
        self.assertRegex(line, hosted_collector.Log.LINE.pattern)
        for private in ("Aaa", "101", self.dir.name, "db.example.test"):
            self.assertNotIn(private, line)

    def test_a_character_with_an_account_number_adds_nothing_to_unasked(self):
        self.rig.fake.account_ids = {"101": "2377"}
        self.rig.ask(SID_A)
        self.rig.run()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.lines(), [])  # read, and answered: nothing was lost

    def test_the_dataset_is_built_as_before(self):
        self.rig.ask(SID_A)
        self.rig.run()
        (row,) = self.rig.rows()
        with open(os.path.join(self.rig.datasets, row["dataset"]), encoding="utf-8") as f:
            self.assertNotIn('"look"', f.read())


if __name__ == "__main__":
    unittest.main()
