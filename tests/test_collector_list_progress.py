"""A pass that is cut inside the player list goes on from there in the next pass (issue 317, the collector's part).

The list used to be kept only when one pass read it to the end, so a pass cut in the middle of it threw the rows away and the next pass began at the
first query again: on a server whose list needs more time than a pass has, nothing was ever built or refreshed and nobody was told. Its reuse time
(300 seconds) also equalled a pass's budget, so a pass that used its budget always found the list expired at the next one, and a first-time player
could be set aside for time that the list and the profiles had used. These tests run the real collector against the stand-in console with a clock of
their own (a read costs `pause` seconds of it, so a pass of 30 seconds with a pause of 20 holds two reads). A small search cap makes a short list
long: the console answers three rows to a search at most, so the list is read as "", then one query per letter until the console's own total is met.
Every Steam id is built from parts so that no public-safety scan reads it as real.
"""
import os, sys, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "tools"), os.path.join(HERE, "..")]

import hosted_collector, hosted_pilot  # noqa: E402
from test_collector_pass_budget import Clock, Cost  # noqa: E402
from test_hosted_collector import AGE, SID_A, SID_B, SID_C, Rig  # noqa: E402

CAP = 3  # rows one search answers at most in these tests
# Five characters: three fillers fill the first answer, "Aaa" (actor 101, Steam id SID_A) turns up for the query "a" and "Bbb" (actor 102, SID_B) for "b".
FIVE = [("2001", "x1"), ("2002", "x2"), ("2003", "x3"), ("101", "Aaa"), ("102", "Bbb")]


class Base(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(hosted_collector, "SEARCH_CAP", CAP)
        patch.start()
        self.addCleanup(patch.stop)

    def crowd(self, rig, players):
        rig.fake.players = list(players)
        rig.fake.search_cap = CAP

    def launch(self, rig, clock, **limits):
        for name, value in limits.items():
            setattr(rig.args, name, value)
        rig.collector = hosted_collector.build_collector(rig.args, log=hosted_collector.Log(rig.logbuf), find=lambda: AGE, sleep=clock.sleep,
                                                         clock=lambda: rig.now, monotonic=clock.monotonic)
        self.addCleanup(self.die, rig.collector)
        return rig.collector

    @staticmethod
    def die(collector):
        if collector.lock_fd is not None:
            os.close(collector.lock_fd)
            collector.lock_fd = None


class Progress(Base):
    def test_two_passes_over_a_list_longer_than_the_budget_finish_it(self):
        rig, clock = Rig(self), Clock()
        self.crowd(rig, FIVE)
        collector = self.launch(rig, clock, pause=20.0, max_seconds=30)  # a pass holds two reads
        rig.ask(SID_B)
        rig.run()
        self.assertEqual(rig.fake.searches, ["", "a"])
        self.assertIn("event=run-cut err=TimeUp", rig.logbuf.getvalue())
        self.assertEqual(collector.listing, {})  # not finished: there is no list yet, whatever has been read
        rig.run()
        self.assertEqual(rig.fake.searches, ["", "a", "b"])  # the second pass went on with "b": it did not begin again
        self.assertEqual(len(collector.listing), 5)
        log = rig.logbuf.getvalue()
        self.assertEqual(log.count("event=listing listed=5 total=5"), 1, log)
        self.assertIsNone(collector.list_walk)
        collector.max_seconds, collector.pause = 300, 0.0  # a quieter console
        self.assertEqual(rig.run()["built"], 1, rig.logbuf.getvalue())
        self.assertEqual([r["steam_id"] for r in rig.rows()], [SID_B])

    def test_every_cut_pass_makes_progress_and_every_query_is_asked_once(self):
        rig, clock = Rig(self), Clock()
        self.crowd(rig, [("%d" % (3000 + i), c) for i, c in enumerate("abcdefghij")])  # ten players: "", then "a" to "j" (11 reads)
        rig.fake.platforms = {}
        collector = self.launch(rig, clock, pause=20.0, max_seconds=30)  # two reads a pass
        rig.ask(SID_A)
        asked = []
        for _ in range(8):
            if collector.listing:
                break
            rig.run()
            asked.append(collector.list_walk.asked if collector.list_walk else None)
        self.assertEqual(asked, [2, 4, 6, 8, 10, None], rig.logbuf.getvalue())  # six passes; None once the walk is done and the list is kept
        self.assertEqual(len(collector.listing), 10)
        self.assertEqual(rig.fake.searches, [""] + list("abcdefghij"))  # nothing was asked twice
        self.assertEqual(rig.logbuf.getvalue().count("event=listing-partial"), 5)  # one line each time a pass left the walk unfinished

    def test_a_list_that_is_not_finished_is_never_taken_for_the_whole_one(self):
        rig, clock = Rig(self), Clock()
        self.crowd(rig, FIVE)
        collector = self.launch(rig, clock, pause=20.0, max_seconds=30)
        rig.ask(SID_B)  # the character of this player ("Bbb") is not in what the first pass reads
        rig.run()
        self.assertEqual(sorted(collector.list_walk.seen.values()), ["Aaa", "x1", "x2", "x3"])  # half a list, kept for the next pass only
        self.assertEqual(collector.listing, {})
        self.assertEqual([q["s"] for q in collector.queue], [SID_B])  # still waiting: not concluded to be absent
        self.assertEqual(collector.negative, {})  # nothing is "missing", "refused" or set aside
        self.assertNotIn("event=dropped", rig.logbuf.getvalue())
        self.assertEqual(collector.actors_for(SID_A), [])  # the partial rows answer no question about anyone
        self.assertEqual(rig.rows(), [])

    def test_the_last_complete_list_is_kept_whole_while_the_next_one_is_read(self):
        rig, clock = Rig(self), Clock()
        collector = self.launch(rig, clock, pause=0.0)
        rig.ask(SID_A)
        self.assertEqual(rig.run()["built"], 1)
        old = collector.listing
        self.assertEqual(sorted(old.values()), ["Aaa", "Bbb"])
        self.crowd(rig, FIVE)  # the server has grown; the old list has expired
        rig.now += collector.list_ttl + 1
        collector.pause, collector.max_seconds = 20.0, 30
        rig.ask(SID_B)
        rig.run()
        self.assertIs(collector.listing, old)  # replaced in one step when the new one is complete, never edited
        self.assertEqual(sorted(old.values()), ["Aaa", "Bbb"])
        self.assertEqual(len(collector.list_walk.seen), 4)
        collector.max_seconds, collector.pause = 300, 0.0
        self.assertEqual(rig.run()["built"], 1, rig.logbuf.getvalue())
        self.assertEqual(len(collector.listing), 5)
        self.assertIsNot(collector.listing, old)

    def test_a_partly_read_list_is_dropped_when_it_is_old(self):
        rig, clock = Rig(self), Clock()
        self.crowd(rig, FIVE)
        collector = self.launch(rig, clock, pause=20.0, max_seconds=30)
        rig.ask(SID_B)
        rig.run()
        self.assertEqual(rig.fake.searches, ["", "a"])
        rig.now += collector.partial_ttl + 1  # too old to go on from: names may have changed hands
        rig.run()
        self.assertEqual(rig.fake.searches, ["", "a", "", "a"])  # it began again

    def test_a_list_is_stamped_when_it_completes_not_when_it_began(self):
        rig, clock = Rig(self), Clock()
        self.crowd(rig, FIVE)
        collector = self.launch(rig, clock, pause=20.0, max_seconds=30)
        rig.ask(SID_B)
        rig.run()
        began = rig.now
        rig.now += 600  # the second pass comes ten minutes later, inside the partial list's life
        rig.run()
        self.assertEqual(collector.listing_at, rig.now)
        self.assertNotEqual(collector.listing_at, began)

    def test_nothing_of_a_partial_list_is_written_down(self):
        rig, clock = Rig(self), Clock()
        self.crowd(rig, FIVE)
        collector = self.launch(rig, clock, pause=20.0, max_seconds=30)
        rig.ask(SID_B)
        rig.run()
        self.assertEqual(len(collector.list_walk.seen), 4)
        everything = rig.every_file_text()
        for name in (b"x1", b"Aaa", b"2001", b"2002"):
            self.assertNotIn(name, everything)  # the state file, the spool and the log hold no name and no actor id of the walk


class Reuse(Base):
    def test_a_complete_list_is_reused_for_longer_than_a_whole_pass_and_the_wait_after_it(self):
        rig, clock = Rig(self), Clock()
        collector = self.launch(rig, clock, pause=0.0)
        self.assertGreater(collector.list_ttl, collector.max_seconds + collector.interval)
        rig.ask(SID_A)
        self.assertEqual(rig.run()["built"], 1)
        self.assertEqual(rig.fake.searches.count(""), 1)
        rig.now += collector.max_seconds + collector.interval  # a pass that used its whole budget, and the wait before the next one
        rig.ask(SID_B)
        self.assertEqual(rig.run()["built"], 1, rig.logbuf.getvalue())
        self.assertEqual(rig.fake.searches.count(""), 1)  # the list of the first pass served the second
        rig.now += collector.list_ttl
        rig.ask(SID_A)
        rig.run()
        self.assertEqual(rig.fake.searches.count(""), 1)  # SID_A already has a row and refreshing is off: no list is needed
        rig.now += collector.list_ttl + 1
        rig.fake.players.append(("103", "Ccc"))
        rig.ask(SID_C)  # a new player: the list is old by now, so it is read again
        rig.run()
        self.assertEqual(rig.fake.searches.count(""), 2)

    def test_the_reuse_time_follows_the_pass_budget_and_the_interval(self):
        rig = Rig(self, max_seconds=900)
        rig.args.interval = 120
        collector = rig.start()
        self.assertEqual(collector.list_ttl, 900 + 120 + hosted_collector.LIST_SLACK)
        self.assertGreater(collector.list_ttl, collector.max_seconds + collector.interval)
        collector.max_seconds = 10
        self.assertEqual(collector.list_ttl, hosted_collector.LIST_TTL)  # never shorter than the base time
        self.assertGreater(hosted_collector.LIST_TTL, hosted_collector.PASS_SECONDS + hosted_collector.DEFAULT_INTERVAL)


class Erasure(Base):
    """What a player deleted stays deleted whatever state the list is in: the portal's own files decide, before the list is looked at."""

    def tombstone_for(self, rig, sid, pepper="a" * 64):
        rig.write_state({"revoked": [], "pepper": pepper, "tombstones": [hosted_pilot.tombstone(pepper, sid)]})

    def test_a_player_who_deleted_their_data_is_refused_while_the_list_is_half_read(self):
        rig, clock = Rig(self), Clock()
        self.crowd(rig, FIVE)
        collector = self.launch(rig, clock, pause=20.0, max_seconds=30)
        rig.ask(SID_A)
        rig.run()
        self.assertEqual(rig.fake.searches, ["", "a"])  # the walk is half read
        self.tombstone_for(rig, SID_A)
        reads = len(rig.fake.requests)
        counts = rig.run()
        self.assertEqual((counts["built"], counts["dropped"], counts["waiting"]), (0, 1, 0), rig.logbuf.getvalue())
        self.assertEqual(len(rig.fake.requests), reads)  # no read for a deleted player: the walk was not gone on with for them either
        self.assertIn("why=refused", rig.logbuf.getvalue())
        self.assertEqual((rig.rows(), os.listdir(rig.datasets)), ([], []))

    def test_a_refresh_of_a_deleted_players_dataset_never_writes_it_again_while_the_list_is_half_read(self):
        rig, clock = Rig(self, refresh_hours=1), Clock()
        collector = self.launch(rig, clock, pause=0.0)
        rig.ask(SID_A)
        self.assertEqual(rig.run()["built"], 1)
        (row,) = rig.rows()
        path = os.path.join(rig.datasets, row["dataset"])
        os.remove(path)  # what the portal's unlink does
        self.tombstone_for(rig, SID_A)
        self.crowd(rig, FIVE)
        rig.now += 2 * 3600  # the dataset is due and the list has expired
        collector.pause, collector.max_seconds = 20.0, 30
        rig.run()
        self.assertFalse(os.path.exists(path))  # not written back
        self.assertEqual(collector.built, {})  # forgotten, as before
        self.assertEqual(collector.list_walk, None)  # and no list was read for it


class WhoUsedTheTime(Base):
    def test_a_cut_that_comes_after_the_list_and_the_profiles_used_the_time_is_not_counted_against_the_player(self):
        rig = Rig(self)
        clock = Cost(rig, "search?q=&", heavy=296)  # the first read of the list costs nearly the whole pass; every other read one second
        collector = self.launch(rig, clock, pause=0.0, max_seconds=300)
        rig.ask(SID_B)
        counts = rig.run()
        log = rig.logbuf.getvalue()
        self.assertIn("event=run-cut err=TimeUp", log)
        self.assertEqual(counts["built"], 0)
        self.assertGreater(len(rig.fake.requests), 3, log)  # the list and both profiles were read, and the build had begun when the clock ran out
        self.assertEqual(collector.cuts, {})  # the build had not the pass to itself, so this cut says nothing about whether it fits
        self.assertNotIn("unbuildable", log)
        self.assertEqual(collector.negative, {})
        # the next pass finds the list and the profiles kept, so the build has the pass to itself and fits in it
        self.assertEqual(rig.run()["built"], 1, rig.logbuf.getvalue())
        self.assertEqual([r["steam_id"] for r in rig.rows()], [SID_B])

    def test_a_build_that_has_the_pass_to_itself_and_does_not_fit_is_still_counted(self):
        rig = Rig(self)
        clock = Cost(rig, "/api/players/102/", heavy=500)  # everything of character 102's build costs far more than the pass has
        collector = self.launch(rig, clock, pause=0.0, max_seconds=300)
        rig.ask(SID_A)
        self.assertEqual(rig.run()["built"], 1, rig.logbuf.getvalue())  # the list and the profiles are read and kept
        rig.ask(SID_B)
        rig.run()
        self.assertEqual(collector.cuts, {collector.hash_of(SID_B): 1}, rig.logbuf.getvalue())  # nothing before the build used the pass


if __name__ == "__main__":
    unittest.main()
