"""Phase B of the hosted portal: per-player datasets with the stricter allow-list, and the two-player leak test.

Every marker below is built from parts so that no public-safety scan reads it as real.
"""
import contextlib, copy, io, json, os, shutil, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import build_hosted, build_portal  # noqa: E402


def feed(tag, n):
    """A feed full of markers that belong to player `tag` only: own values (shown) and other people's values (never)."""
    return {"server": {"name": "Example Server"}, "observedAt": "2026-11-30T10:00:00Z", "playtimeSeconds": 3600, "mapEnabled": True,
            "player": {
                "steamId": tag + "-steam", "accountId": tag + "-acct",
                "overview": {"characterName": "Char" + tag, "level": 5, "faction": "Atreides", "guild": "Guild" + tag, "online": True,
                             "map": "Hagga Basin", "x": 100 + n, "y": 200 + n, "z": 7000 + n, "steamId": tag + "-steam"},
                "wallet": {"solaris": 1000 + n, "intel": 10 + n},
                "vehicles": [{"id": tag + "-veh", "type": "Buggy", "name": "Veh" + tag, "condition_percent": 50, "fuel_percent": 60,
                              "map": "Hagga Basin", "x": 300 + n, "y": 400 + n, "z": 1}],
                "bases": [{"id": tag + "-base", "name": "Base" + tag, "type": "Permanent base", "ownership": "Owned", "buildingCount": 10,
                           "x": 500 + n, "y": 600 + n, "z": 2, "permissions": [tag + "-perm"], "shared_with": [{"name": "Friend" + tag}]}],
                "guild": {"name": "Guild" + tag, "role": "Leader", "membershipCount": 3,
                          "members": [{"name": "MateA" + tag, "role": "Officer" + tag, "level": 40 + n, "status": "Online" + tag,
                                       "id": tag + "-mid", "lastSeen": "seen" + tag},
                                      {"name": "MateB" + tag, "role": "Member", "level": 3, "status": "Offline"}],
                          "onlineMembers": ["MateA" + tag]},
                "serverInfo": {"name": "Example Server", "transfers": {"worldClosingSoon": False}},
            }}


# What belongs to one player only, as text that could be found in the other's file.
def markers(tag):
    return ["Char" + tag, "Guild" + tag, "Veh" + tag, "Base" + tag, "MateA" + tag, "MateB" + tag, "Officer" + tag, "Online" + tag,
            "seen" + tag, "Friend" + tag, tag + "-steam", tag + "-acct", tag + "-veh", tag + "-base", tag + "-perm", tag + "-mid"]


class Hosted(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.work)
        self.root, self.out = os.path.join(self.work, "servers"), os.path.join(self.work, "hosted")
        os.mkdir(self.root)

    def add(self, name, value, config=None):
        folder = os.path.join(self.root, name)
        os.makedirs(folder)
        with open(os.path.join(folder, "server.json"), "w", encoding="utf-8") as f:
            json.dump(config or {"source": "file"}, f)
        with open(os.path.join(folder, "feed.json"), "w", encoding="utf-8") as f:
            json.dump(value, f)

    def build(self, wanted):
        problems = []
        count = build_hosted.build(self.root, self.out, wanted, problems=problems)
        return count, problems

    def files(self):
        with open(os.path.join(self.out, "index.json"), encoding="utf-8") as f:
            rows = json.load(f)["players"]
        out = {}
        for r in rows:
            with open(os.path.join(self.out, r["file"]), encoding="utf-8") as f:
                out[r["label"]] = f.read()
        return rows, out

    def test_two_players_never_see_a_trace_of_each_other(self):
        self.add("alpha", feed("Aaa", 1), {"source": "file", "person": "Alt" + "Aaa"})
        self.add("beta", feed("Bbb", 2), {"source": "file", "person": "Alt" + "Bbb"})
        count, problems = self.build(["alpha", "beta"])
        self.assertEqual((count, problems), (2, []))
        rows, text = self.files()
        for mine, theirs in (("alpha", "Bbb"), ("beta", "Aaa")):
            for marker in markers(theirs):
                self.assertNotIn(marker, text[mine], "%s's file holds %s" % (mine, marker))
        # and a player's own file holds their own shown values (the check is not vacuous) but none of the forbidden ones
        data = json.loads(text["alpha"])
        self.assertIn("CharAaa", text["alpha"])
        self.assertIn("BaseAaa", text["alpha"])
        for never in ("MateAAaa", "MateBAaa", "OfficerAaa", "OnlineAaa", "seenAaa", "FriendAaa", "Aaa-steam", "Aaa-acct", "Aaa-veh", "Aaa-base", "Aaa-perm", "Aaa-mid", "AltAaa"):
            self.assertNotIn(never, text["alpha"])
        self.assertEqual(build_hosted.forbidden_keys(data), [])
        self.assertIsNone(data["person"])
        self.assertNotIn("7001", text["alpha"])  # the height of the character's position
        self.assertEqual(data["player"]["overview"]["x"], 101)  # x and y stay for the owner's own view

    def test_the_guild_is_a_name_a_count_and_the_viewers_own_role(self):
        self.add("alpha", feed("Aaa", 1))
        self.build(["alpha"])
        _, text = self.files()
        guild = json.loads(text["alpha"])["player"]["guild"]
        self.assertEqual(guild, {"name": "GuildAaa", "role": "Leader", "membershipCount": 3})

    def test_a_missing_count_is_filled_in_from_the_member_list_before_the_list_is_cut(self):
        value = feed("Aaa", 1)
        del value["player"]["guild"]["membershipCount"]
        self.add("alpha", value)
        self.build(["alpha"])
        _, text = self.files()
        self.assertEqual(json.loads(text["alpha"])["player"]["guild"]["membershipCount"], 2)
        self.assertNotIn("MateAAaa", text["alpha"])

    def test_the_input_feed_is_not_changed(self):
        value = feed("Aaa", 1)
        del value["player"]["guild"]["membershipCount"]
        before = copy.deepcopy(value)
        build_hosted.hosted_dataset(value, {}, 1, "S")
        self.assertEqual(value, before)

    def test_files_are_named_by_random_tokens_and_keep_their_name_between_runs(self):
        self.add("alpha", feed("Aaa", 1))
        self.add("beta", feed("Bbb", 2))
        self.build(["alpha", "beta"])
        first, _ = self.files()
        for row in first:
            self.assertRegex(row["file"], r"^[0-9a-f]{32}\.json$")
            for word in ("alpha", "beta", "Aaa", "Bbb"):
                self.assertNotIn(word, row["file"])
        self.assertNotEqual(first[0]["file"], first[1]["file"])
        self.build(["alpha", "beta"])
        again, _ = self.files()
        self.assertEqual(first, [{"label": r["label"], "file": r["file"]} for r in again])

    def test_a_player_taken_off_the_list_loses_their_file(self):
        self.add("alpha", feed("Aaa", 1))
        self.add("beta", feed("Bbb", 2))
        self.build(["alpha", "beta"])
        rows, _ = self.files()
        beta_file = [r["file"] for r in rows if r["label"] == "beta"][0]
        self.build(["alpha"])
        self.assertFalse(os.path.exists(os.path.join(self.out, beta_file)))
        self.assertEqual([r["label"] for r in self.files()[0]], ["alpha"])

    def test_an_unknown_name_is_reported_and_skipped(self):
        self.add("alpha", feed("Aaa", 1))
        count, problems = self.build(["alpha", "nobody"])
        self.assertEqual(count, 1)
        self.assertTrue(any("nobody" in p and "no such server folder" in p for p in problems))

    def test_a_dataset_that_would_hold_a_forbidden_key_is_not_written(self):
        original = build_hosted.HOSTED_ALLOW
        widened = copy.deepcopy(original)
        widened["guild"] = copy.deepcopy(build_portal.ALLOW["guild"])  # as if someone widened the allow-list by mistake
        build_hosted.HOSTED_ALLOW = widened
        self.addCleanup(setattr, build_hosted, "HOSTED_ALLOW", original)
        self.add("alpha", feed("Aaa", 1))
        count, problems = self.build(["alpha"])
        self.assertEqual(count, 0)
        self.assertTrue(any("forbidden key" in p for p in problems), problems)
        self.assertEqual(
            [f for f in os.listdir(self.out) if f != "index.json"], [])

    def test_the_players_file_is_checked(self):
        path = os.path.join(self.work, "players.json")
        for bad in ('{"players": "alpha"}', '{"players": [1]}', "[]", '{"players": ["%s"]}' % "x", ):
            with open(path, "w", encoding="utf-8") as f:
                f.write(bad)
            if bad == '{"players": ["x"]}':
                self.assertEqual(build_hosted.read_players(path), ["x"])
            else:
                with self.assertRaises(ValueError):
                    build_hosted.read_players(path)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"players": ["p%d" % i for i in range(build_hosted.MAX_PLAYERS + 1)]}, f)
        with self.assertRaises(ValueError):
            build_hosted.read_players(path)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"players": ["a", " a ", "b"]}, f)
        self.assertEqual(build_hosted.read_players(path), ["a", "b"])  # no repeats

    def test_the_command_line_writes_and_says_nothing_is_hosted(self):
        self.add("alpha", feed("Aaa", 1))
        players = os.path.join(self.work, "players.json")
        with open(players, "w", encoding="utf-8") as f:
            json.dump({"players": ["alpha"]}, f)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as stop:
            build_hosted.main(["--players", players, "--root", self.root, "--out", self.out])
        self.assertEqual(stop.exception.code, 0)
        self.assertIn("nothing is hosted", out.getvalue())


class Allowlist(unittest.TestCase):
    def test_the_hosted_allow_list_only_narrows_the_private_one(self):
        def paths(spec, prefix=""):
            if isinstance(spec, dict):
                return {p for k, v in spec.items() for p in ({prefix + k} | paths(v, prefix + k + "."))}
            if isinstance(spec, list):
                return paths(spec[0], prefix + "[].")
            return set()
        self.assertEqual(paths(build_hosted.HOSTED_ALLOW) - paths(build_portal.ALLOW), set())
        removed = paths(build_portal.ALLOW) - paths(build_hosted.HOSTED_ALLOW)
        self.assertEqual(removed, {"guild.members", "guild.members.[].name", "guild.members.[].role", "guild.members.[].level",
                                   "guild.members.[].status", "guild.onlineMembers"})

    def test_the_private_build_is_unchanged(self):
        self.assertIn("members", build_portal.ALLOW["guild"])
        self.assertNotIn("members", build_hosted.HOSTED_ALLOW["guild"])

    def test_the_sample_datasets_pass_the_forbidden_key_check_apart_from_the_guild_roster(self):
        for n in (1, 2, 3):
            with open(os.path.join(ROOT, "portal", "sample", "d%d.json" % n), encoding="utf-8") as f:
                data = json.load(f)
            found = [p for p in build_hosted.forbidden_keys(data) if "members" not in p.lower() and not p.startswith("person")]
            self.assertEqual(found, [], "sample d%d" % n)


if __name__ == "__main__":
    unittest.main()
