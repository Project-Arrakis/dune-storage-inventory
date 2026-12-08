"""A pass that is cut inside the player list goes on from there in the next pass (issue 317, the collector's part).

The list used to be kept only when one pass read it to the end, so a pass cut in the middle of it threw the rows away and the next pass began at the
first query again: on a server whose list needs more time than a pass has, nothing was ever built or refreshed and nobody was told. Its reuse time
(300 seconds) also equalled a pass's budget, so a pass that used its budget always found the list expired at the next one, and a first-time player
could be set aside for time that the list and the profiles had used. These tests run the real collector against the stand-in console with a clock of
their own (a read costs `pause` seconds of it, so a pass of 30 seconds with a pause of 20 holds two reads). A small search cap makes a short list
long: the console answers three rows to a search at most, so the list is read as "", then one query per letter until the console's own total is met.
Every Steam id is built from parts so that no public-safety scan reads it as real.
"""
import collections, os, sys, unittest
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
        self.assertEqual(rig.fake.searches, ["", "a", "b", ""])  # the second pass went on with "b" (it did not begin again), then asked the total once more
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
        self.assertEqual(rig.fake.searches, [""] + list("abcdefghij") + [""])  # nothing was asked twice, but the total, once more when the walk was done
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
        self.assertIn(SID_A.encode(), rig.every_file_text())  # the waiting ask is in the saved queue
        self.tombstone_for(rig, SID_A)
        reads = len(rig.fake.requests)
        counts = rig.run()
        self.assertEqual((counts["built"], counts["waiting"]), (0, 0), rig.logbuf.getvalue())
        self.assertEqual(len(rig.fake.requests), reads)  # no read for a deleted player: the walk was not gone on with for them either
        self.assertEqual(collector.queue, [])
        self.assertNotIn(SID_A.encode(), rig.every_file_text())  # and the Steam id is not left in the saved queue for the rest of the walk
        self.assertEqual((rig.rows(), os.listdir(rig.datasets)), ([], []))

    def test_an_ask_that_is_not_reached_by_the_pass_does_not_keep_a_deleted_players_id_in_the_saved_queue(self):
        rig, clock = Rig(self), Clock()
        self.crowd(rig, FIVE)
        collector = self.launch(rig, clock, pause=20.0, max_seconds=30)
        rig.ask(SID_B)
        rig.ask(SID_A)  # behind the first: the pass is cut in the first one, so this one is not reached
        rig.run()
        self.assertEqual(sorted(q["s"] for q in collector.queue), sorted([SID_A, SID_B]))
        self.tombstone_for(rig, SID_A)
        rig.run()
        self.assertEqual([q["s"] for q in collector.queue], [SID_B])  # taken out at the start of the pass, though nothing asked about it
        self.assertNotIn(SID_A.encode(), rig.every_file_text())

    def test_an_ask_that_is_too_old_does_not_wait_in_the_saved_queue_for_the_walk(self):
        rig, clock = Rig(self), Clock()
        self.crowd(rig, FIVE)
        collector = self.launch(rig, clock, pause=20.0, max_seconds=30)
        rig.ask(SID_A)
        rig.run()
        self.assertEqual([q["s"] for q in collector.queue], [SID_A])
        rig.now += hosted_collector.hosted_spool.MAX_AGE + 1
        reads = len(rig.fake.requests)
        rig.run()
        self.assertEqual(collector.queue, [])
        self.assertEqual(len(rig.fake.requests), reads)
        self.assertNotIn(SID_A.encode(), rig.every_file_text())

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
        walk = hosted_collector.ListWalk(rig.now)  # a half-read list is waiting: three rows read, the queries from "a" still to ask
        walk.seen, walk.asked, walk.todo, walk.passes = {"2001": "x1", "2002": "x2", "2003": "x3"}, 1, collections.deque("abc"), 1
        collector.list_walk = walk
        collector.pause, collector.max_seconds = 20.0, 30
        reads = len(rig.fake.requests)
        rig.run()
        self.assertFalse(os.path.exists(path))  # not written back
        self.assertEqual(collector.built, {})  # forgotten, as before
        self.assertIs(collector.list_walk, walk)  # the walk was not touched ...
        self.assertEqual((walk.asked, list(walk.todo), len(walk.seen)), (1, ["a", "b", "c"], 3))
        self.assertEqual(len(rig.fake.requests), reads)  # ... and not one read was made for the deleted player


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

class WalkEdges(Base):
    def test_a_failure_that_is_not_the_clock_leaves_the_walk_where_it_was(self):
        rig, clock = Rig(self), Clock()
        self.crowd(rig, FIVE)
        collector = self.launch(rig, clock, pause=0.0)
        rig.fake.override["/api/players/search?q=b&page=0&pageSize=%d" % CAP] = (500, {})  # the console fails on the third query
        rig.ask(SID_B)
        rig.run()
        self.assertIn("event=run-stopped err=PlayersUnavailable", rig.logbuf.getvalue())
        self.assertEqual((collector.list_walk.asked, collector.list_walk.todo[0], len(collector.list_walk.seen)), (2, "b", 4))
        self.assertEqual(collector.listing, {})
        del rig.fake.override["/api/players/search?q=b&page=0&pageSize=%d" % CAP]
        self.assertEqual(rig.run()["built"], 1, rig.logbuf.getvalue())
        self.assertEqual(rig.fake.searches[:3], ["", "a", "b"])  # the failed query was asked again, nothing before it was

    def test_the_query_limit_holds_for_the_whole_walk_not_for_each_pass(self):
        rig, clock = Rig(self), Clock()
        self.crowd(rig, [("%d" % (3000 + i), c) for i, c in enumerate("abcdefghij")])
        rig.fake.platforms = {}
        collector = self.launch(rig, clock, pause=20.0, max_seconds=30)  # two reads a pass
        rig.ask(SID_A)
        with mock.patch.object(hosted_collector, "MAX_LIST_QUERIES", 4):
            for _ in range(6):
                if collector.listing:
                    break
                rig.run()
        self.assertEqual(rig.fake.searches, ["", "a", "b", "c"])  # four queries in all, over two passes
        self.assertIn("event=listing-incomplete listed=3 total=10", rig.logbuf.getvalue())
        self.assertEqual(len(collector.listing), 3)

    def test_a_character_made_while_the_walk_went_on_is_not_left_out_of_the_list(self):
        rig, clock = Rig(self), Clock()
        self.crowd(rig, FIVE)
        collector = self.launch(rig, clock, pause=20.0, max_seconds=30)
        rig.ask(SID_B)
        rig.run()
        self.assertEqual(collector.list_walk.total, 5)
        rig.fake.players.append(("2005", "Ddd"))  # made after the first answer was read
        collector.pause, collector.max_seconds = 0.0, 300
        rig.run()
        self.assertIn("Ddd", collector.listing.values())  # the old total of 5 was reached with queries left: the total was asked again
        self.assertEqual(len(collector.listing), 6)
        self.assertEqual(rig.fake.searches[:6], ["", "a", "b", "", "c", "d"])
        self.assertNotIn("listing-incomplete", rig.logbuf.getvalue())

    def test_a_character_the_walk_cannot_reach_is_said_to_be_missing_from_the_list(self):
        rig, clock = Rig(self), Clock()
        self.crowd(rig, FIVE)
        collector = self.launch(rig, clock, pause=20.0, max_seconds=30)
        rig.ask(SID_B)
        rig.run()
        rig.fake.players.append(("2005", "魔法"))  # a name with none of the characters the walk tries
        collector.pause, collector.max_seconds = 0.0, 300
        rig.run()
        self.assertEqual(len(collector.listing), 5)
        self.assertIn("event=listing-incomplete listed=5 total=6", rig.logbuf.getvalue())

    def test_a_walk_that_is_dropped_for_its_age_says_so(self):
        rig, clock = Rig(self), Clock()
        self.crowd(rig, FIVE)
        collector = self.launch(rig, clock, pause=20.0, max_seconds=30)
        rig.ask(SID_B)
        rig.run()
        rig.now += collector.partial_ttl + 1
        rig.run()
        self.assertIn("event=listing-restart listed=4 queries=2", rig.logbuf.getvalue())

    def test_the_run_line_counts_the_list_queries_a_pass_answered(self):
        rig, clock = Rig(self), Clock()
        self.crowd(rig, FIVE)
        self.launch(rig, clock, pause=20.0, max_seconds=30)
        rig.ask(SID_B)
        rig.run()
        rig.run()
        runs = [l for l in rig.logbuf.getvalue().splitlines() if "event=run " in l]
        self.assertRegex(runs[0], r" listed=2( |$)")
        self.assertRegex(runs[1], r" listed=0( |$)")  # "b" completes the list (and the total is asked once more): a finished list is not a walk, the pass is counted as before


class CutInSharedWork(Base):
    def test_a_cut_in_the_profiles_does_not_send_the_request_behind_the_others(self):
        rig, clock = Rig(self), Clock()
        collector = self.launch(rig, clock, pause=20.0, max_seconds=30)  # two reads a pass: the list and one profile, then the next pass
        rig.ask(SID_B)
        rig.run()
        self.assertIsNone(collector.cut_key)  # not this request's cut
        rig.run()
        self.assertIsNone(collector.sit_out)  # so it does not miss the next pass
        self.assertEqual([q["s"] for q in collector.queue], [SID_B])

    def test_a_due_dataset_cut_in_the_list_keeps_its_turn(self):
        rig, clock = Rig(self, refresh_hours=1), Clock()
        collector = self.launch(rig, clock, pause=0.0)
        rig.ask(SID_A)
        self.assertEqual(rig.run()["built"], 1)
        (token,) = collector.built
        self.crowd(rig, FIVE)
        rig.now += 2 * 3600  # due, and the list has expired
        due = collector.built[token]["at"]
        collector.pause, collector.max_seconds = 20.0, 30
        for _ in range(2):  # twice in a row it is cut in the list and the profiles, whose time is not its own
            rig.run()
            self.assertEqual(collector.built[token]["at"], due)
        self.assertIsNone(collector.cut_key)


class Counted(Base):
    def test_a_call_that_is_cut_or_fails_before_its_first_answer_is_not_a_pass_of_the_walk(self):
        rig, clock = Rig(self), Clock()
        collector = self.launch(rig, clock, pause=0.0)
        path = "/api/players/search?q=&page=0&pageSize=%d" % CAP
        rig.fake.override[path] = (500, {})  # the console fails on the very first query
        rig.ask(SID_A)
        rig.run()
        self.assertEqual(collector.list_walk.passes, 0)
        del rig.fake.override[path]
        self.assertEqual(rig.run()["built"], 1, rig.logbuf.getvalue())
        self.assertEqual(rig.fake.searches.count(""), 1)  # the walk finished in its first pass that worked: there is no second look at the total

    def test_a_walk_that_ends_on_its_last_query_asks_the_total_again_and_a_re_ask_that_is_cut_is_made_again(self):
        rig, clock = Rig(self), Clock()
        self.crowd(rig, FIVE)
        collector = self.launch(rig, clock, pause=20.0, max_seconds=15)  # one read a pass
        rig.ask(SID_B)
        for _ in range(3):
            rig.run()
        self.assertEqual(rig.fake.searches, ["", "a", "b"])
        self.assertEqual(collector.listing, {})  # "b" reached the total, and the next read (the total again) is the next pass
        rig.run()
        self.assertEqual(rig.fake.searches, ["", "a", "b", ""])
        self.assertEqual(len(collector.listing), 5)
        self.assertEqual(rig.logbuf.getvalue().count("event=listing listed=5 total=5"), 1)


class Priced(Clock):
    """A clock that also moves with the reads the stand-in console has served: a read of a path that holds one of the texts costs that many
    seconds, any other read one second."""

    def __init__(self, rig, prices):
        super().__init__()
        self.rig, self.prices = rig, prices

    def monotonic(self):
        return self.now + sum(next((p for text, p in self.prices if text in path), 1) for _, path in self.rig.fake.requests)


class Boundary(Base):
    """The build had the pass to itself when it began with at least ALONE_SHARE (nine tenths) of the pass left: the line is pinned from both sides."""

    def counts_after(self, list_cost):
        rig = Rig(self)
        clock = Priced(rig, [("search?q=&", list_cost), ("/api/players/102/", 500)])  # the first read of the list costs `list_cost`; character 102's build far more than a pass
        collector = self.launch(rig, clock, pause=0.0, max_seconds=100)
        rig.ask(SID_B)
        rig.run()
        self.assertIn("event=run-cut err=TimeUp", rig.logbuf.getvalue())
        return collector.cuts

    def test_a_build_that_began_with_seven_tenths_of_the_pass_left_is_not_blamed(self):
        self.assertEqual(self.counts_after(28), {})  # 100 - 28 - two profile reads = 70 seconds left

    def test_a_build_that_began_with_nearly_the_whole_pass_left_is_blamed(self):
        collector_cuts = self.counts_after(5)  # 93 seconds left
        self.assertEqual(list(collector_cuts.values()), [1])


class LastQuery(Base):
    def test_a_walk_that_ends_on_its_very_last_query_asks_the_total_again_too(self):
        rig, clock = Rig(self), Clock()
        self.crowd(rig, [("4001", "p"), ("4002", "q"), ("4003", "r"), ("4004", "9")])  # "p", "q", "r" fill the first answer; "9" is the last query of all
        rig.fake.platforms = {}
        collector = self.launch(rig, clock, pause=20.0, max_seconds=410)  # about twenty reads a pass: the walk takes two
        rig.ask(SID_A)
        rig.run()
        self.assertIsNotNone(collector.list_walk)
        rig.run()
        self.assertEqual(len(collector.listing), 4)
        self.assertEqual(rig.fake.searches, [""] + list("abcdefghijklmnopqrstuvwxyz0123456789") + [""])


class Blame(Base):
    """Who is set aside for the clock: the player whose own build does not fit in a pass, not one that came after other work used it."""

    def passes_until_set_aside(self, rig, collector, each=lambda: None):
        for n in range(1, 9):
            each()
            rig.run()
            if not collector.queue:
                return n
        return None

    def test_a_player_whose_second_character_does_not_fit_is_set_aside_all_the_same(self):
        rig = Rig(self)
        rig.fake.players.append(("103", "Ccc"))
        rig.fake.platforms["103"] = {"platform_id": SID_B, "platform_name": "Steam"}  # a second character of the same Steam id
        clock = Cost(rig, "/api/players/103/", heavy=500)  # the second one's build costs far more than the pass has
        collector = self.launch(rig, clock, pause=0.0, max_seconds=300)
        rig.ask(SID_A)
        self.assertEqual(rig.run()["built"], 1)  # the list and the profiles are read and kept
        rig.ask(SID_B)
        n = self.passes_until_set_aside(rig, collector)
        log = rig.logbuf.getvalue()
        self.assertIsNotNone(n, log)  # the first character's reads are before the cut, but they are this player's own work
        self.assertIn("event=unbuildable err=TimeUp", log)
        self.assertEqual(sorted(r["steam_id"] for r in rig.rows()), [SID_A])

    def test_one_cheap_profile_read_again_does_not_clear_the_blame_of_a_build_that_never_fits(self):
        rig = Rig(self, max_seconds=900)
        rig.fake.players.append(("103", "Ccc"))
        rig.fake.platforms["103"] = {"platform_id": None, "platform_name": "Steam"}  # no Steam id: its profile is read again every PROFILE_FAIL_TTL
        clock = Cost(rig, "/api/players/102/", heavy=500)
        collector = self.launch(rig, clock, pause=0.0, max_seconds=900)
        rig.ask(SID_A)
        self.assertEqual(rig.run()["built"], 1)

        def later():
            rig.now += hosted_collector.PROFILE_FAIL_TTL + 1  # the profile that gave no Steam id is read again in this pass (one read of one second)

        rig.ask(SID_B)
        n = self.passes_until_set_aside(rig, collector, later)
        self.assertIsNotNone(n, rig.logbuf.getvalue())
        self.assertIn("event=unbuildable err=TimeUp", rig.logbuf.getvalue())
        self.assertGreater(rig.fake.requests.count(("GET", "/api/players/103")), 1)  # and it really was read again



if __name__ == "__main__":
    unittest.main()
