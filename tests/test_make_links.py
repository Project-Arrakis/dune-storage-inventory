"""tools/make_links.py: the link table made from the console, read-only, with no Steam id in any output.

Every Steam id below is made-up text built from parts, so that no public-safety scan reads it as real.
"""
import contextlib, io, json, os, secrets, shutil, sys, tempfile, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import build_hosted, hosted_pilot, make_links  # noqa: E402
from fake_console import KEY, FakeConsole  # noqa: E402

SID_A = "7656119" + "0000000111"
SID_B = "7656119" + "0000000222"
TAIL_A = SID_A[-4:]


def token():
    return secrets.token_hex(16) + ".json"


class Env(unittest.TestCase):
    def setUp(self):
        self.fake = FakeConsole()
        self.addCleanup(self.fake.close)
        self.fake.players = [("501", "Tester"), ("502", "Tester Two"), ("503", "Other")]
        self.fake.tabs = True
        self.fake.platforms = {"501": {"platform_id": SID_A, "platform_name": "Steam"},
                               "502": {"platform_id": SID_B, "platform_name": "Steam"},
                               "503": {"platform_id": "7656119" + "0000000333", "platform_name": "Steam"}}
        self.work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.work)
        before = os.getcwd()
        os.chdir(self.work)  # the tool wants its table under ./data/, as in the real project
        self.addCleanup(os.chdir, before)
        self.root = os.path.join("data", "servers")
        self.hosted = os.path.join("data", "hosted")
        os.makedirs(self.root)
        os.makedirs(self.hosted)
        self.rows, self.tokens = [], {}
        environment = mock.patch.dict(os.environ, {"TEST_DUNE_KEY": KEY, "TEST_DUNE_KEY_TWO": KEY, "TEST_DUNE_KEY_THREE": KEY})
        environment.start()
        self.addCleanup(environment.stop)
        self.players_file = os.path.join("data", "hosted-players.json")

    def add(self, name, character, key_env="TEST_DUNE_KEY", host="127.0.0.1", **extra):
        """A server folder that points at the fake console, and its row in index.json (as build_hosted would write it).
        The tool finds a player by "playerId" only (issue 299), so the folder gets the id of the first fake player of that character
        name unless the test says otherwise; playerId=None leaves the key out."""
        config = dict({"source": "api", "url": self.fake.url.replace("127.0.0.1", host), "character": character, "keyEnv": key_env,
                       "playerId": next((a for a, n in self.fake.players if n == character), None)}, **extra)
        if config["playerId"] is None:
            del config["playerId"]
        folder = os.path.join(self.root, name)
        os.makedirs(folder)
        with open(os.path.join(folder, "server.json"), "w", encoding="utf-8") as f:
            json.dump(config, f)
        self.tokens[name] = token()
        self.rows.append({"label": name, "file": self.tokens[name], "fp": build_hosted.fingerprint(config)})
        return config

    def second_console_folder(self):
        """A folder name for a second login on the same console: the host with _port, which the key check allows."""
        return "127.0.0.1_%d" % self.fake.server.server_address[1]

    def finish(self, wanted=None):
        with open(os.path.join(self.hosted, "index.json"), "w", encoding="utf-8") as f:
            json.dump({"schema": 1, "players": self.rows}, f)
        with open(self.players_file, "w", encoding="utf-8") as f:
            json.dump({"players": wanted or [r["label"] for r in self.rows]}, f)

    def run_tool(self, *more):
        """(exit code or message, stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as done:
            make_links.main(["--players", self.players_file, "--pause", "0"] + list(more))
        return done.exception.code, out.getvalue(), err.getvalue()

    def table(self):
        with open(os.path.join("data", "hosted-links.json"), encoding="utf-8") as f:
            return json.load(f)["links"]


class Links(Env):
    def test_one_player_is_linked_read_only_with_one_profile_read(self):
        self.add("127.0.0.1", "Tester")
        self.finish()
        code, out, err = self.run_tool()
        self.assertEqual(code, 0, err)
        rows = self.table()
        self.assertEqual([(r["steam_id"], r["dataset"], r["status"]) for r in rows], [(SID_A, self.tokens["127.0.0.1"], "active")])
        self.assertTrue(hosted_pilot.STEAM_ID.fullmatch(rows[0]["steam_id"]) and hosted_pilot.TOKEN_FILE.fullmatch(rows[0]["dataset"]))
        self.assertEqual({m for m, _ in self.fake.requests}, {"GET"})
        paths = [p.split("?")[0] for _, p in self.fake.requests]
        self.assertEqual(paths, ["/api/players/501"])  # the player id from server.json, then ONE profile read: no name search
        self.assertIn("1 link row written", out)

    def test_the_pilot_reads_the_table_the_tool_wrote(self):
        self.add("127.0.0.1", "Tester")
        self.add("localhost", "Other", "TEST_DUNE_KEY_TWO", host="localhost")
        self.finish()
        self.assertEqual(self.run_tool()[0], 0)
        with open(os.path.join("data", "hosted-links.json"), encoding="utf-8") as f:
            value = json.load(f)
        links = hosted_pilot.Links(value["links"], b"k" * 32)
        self.assertEqual(links.flags, [])
        self.assertEqual(len(links.active), 2)

    def test_a_player_id_in_server_json_is_the_only_way_to_find_the_player(self):
        self.add("127.0.0.1", "Tester", playerId="502")
        self.finish()
        self.assertEqual(self.run_tool()[0], 0)
        self.assertEqual([p.split("?")[0] for _, p in self.fake.requests], ["/api/players/502"])
        self.assertEqual(self.table()[0]["steam_id"], SID_B)

    def test_a_folder_without_a_player_id_is_refused_and_the_console_is_not_asked(self):
        """Issue 299: there is no name search to fall back to. A name alone is never a link."""
        self.add("127.0.0.1", "Tester", playerId=None)
        self.finish()
        code, out, err = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIn("127.0.0.1: no link made", err)
        self.assertIn('no "playerId"', err)
        self.assertIn("never finds a Steam id by character name", err)
        self.assertIn("tools/build_hosted.py again", err)  # the dataset's fingerprint includes playerId, so a new build is needed
        self.assertEqual(self.fake.requests, [])  # not one request: no search, no profile read
        self.assertFalse(os.path.exists(os.path.join("data", "hosted-links.json")))
        for never in (SID_A, SID_B):
            self.assertNotIn(never, out + err)

    def test_two_characters_with_one_name_are_told_apart_by_the_player_id_and_never_by_name(self):
        self.fake.players.append(("510", "Tester"))  # a namesake of player 501
        self.fake.platforms["510"] = {"platform_id": "7656119" + "0000000444", "platform_name": "Steam"}
        self.add("127.0.0.1", "Tester", playerId="510")  # the id picks the namesake; the name would have matched two players
        self.finish()
        code, out, err = self.run_tool()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.table()[0]["steam_id"], "7656119" + "0000000444")
        self.assertEqual([p.split("?")[0] for _, p in self.fake.requests], ["/api/players/510"])  # no /api/players/search
        # the same folder without the id is refused, not matched by name (even though the two players share it)
        os.remove(os.path.join("data", "hosted-links.json"))
        self.fake.requests.clear()
        path = os.path.join(self.root, "127.0.0.1", "server.json")
        with open(path, encoding="utf-8") as f:
            config = json.load(f)
        del config["playerId"]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(config, f)
        code, _, err = self.run_tool()
        self.assertEqual(code, 1)
        self.assertEqual(self.fake.requests, [])

    def test_a_steam_id_typed_as_the_player_id_is_refused_before_any_request(self):
        """A Steam id in "playerId" passes the digits check of servers.py; it would go into the request path (the console's access log)
        and come back as a 404 reported as a missing scope. It is refused first, with its own message that never repeats it."""
        for value in (SID_A, int(SID_A), "9" * 15):
            with self.subTest(value=str(value)[:4]):
                self.fake.requests.clear()
                shutil.rmtree(self.root)
                os.makedirs(self.root)
                self.rows.clear()
                self.add("127.0.0.1", "Tester", playerId=value)
                self.finish()
                code, out, err = self.run_tool()
                self.assertEqual(code, 1)
                self.assertIn("looks like a Steam id", err)
                self.assertNotIn("players:read", err)
                self.assertEqual(self.fake.requests, [])  # nothing was sent, so the console's log never holds it
                self.assertNotIn(str(value), out + err)

    def test_the_tool_never_searches_players_by_name(self):
        with open(make_links.__file__, encoding="utf-8") as f:
            source = f.read()
        self.assertNotIn("_find_player", source)
        self.assertNotIn("players/search", source)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as done:
            make_links.main(["--help"])
        self.assertEqual(done.exception.code, 0)
        self.assertRegex(" ".join(out.getvalue().split()), r"never by character name")  # the help text says so

    def test_a_profile_for_a_different_character_is_refused(self):
        self.fake.platforms["501"]["actor_id"] = "999"
        self.add("127.0.0.1", "Tester")
        self.finish()
        code, _, err = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIn("different character", err)

    def test_players_that_are_not_steam_or_not_a_steam_id_are_skipped_by_folder(self):
        bad = {"501": {"platform_name": "Epic"},
               "502": {"platform_id": "7656119" + "012345"},  # too short
               "503": {"platform_id": None}}  # missing
        self.fake.platforms.update(bad)
        self.add("127.0.0.1", "Tester")
        self.add("localhost", "Tester Two", "TEST_DUNE_KEY_TWO", host="localhost")
        self.add(self.second_console_folder(), "Other", "TEST_DUNE_KEY_THREE")
        self.finish()
        code, out, err = self.run_tool()
        self.assertEqual(code, 1)  # nothing usable
        for folder in ("127.0.0.1", "localhost"):
            self.assertIn("%s: no link made" % folder, err)
        self.assertIn("does not say this player is on Steam", err)
        self.assertIn("not a Steam id", err)
        for never in (SID_A, SID_B, "7656119" + "012345"):
            self.assertNotIn(never, out + err)
        self.assertFalse(os.path.exists(os.path.join("data", "hosted-links.json")))

    def test_a_platform_id_that_is_not_text_is_refused(self):
        for value in (int(SID_A), ["x"], {"id": 1}, SID_A + "0", "x" + SID_A):
            self.fake.platforms["501"] = {"platform_id": value, "platform_name": "Steam"}
            self.assertIsNone(make_links.platform_of(_Fake(self.fake), "501")[0], value)
        self.fake.platforms["501"] = {"platform_id": SID_A, "platform_name": "STEAM "}  # the name is compared without case
        self.assertEqual(make_links.platform_of(_Fake(self.fake), "501"), (SID_A, None))

    def test_two_folders_with_the_same_steam_id_make_two_active_rows(self):
        self.fake.platforms["502"] = {"platform_id": SID_A, "platform_name": "Steam"}  # one person, two characters
        self.add("127.0.0.1", "Tester")
        self.add("localhost", "Tester Two", "TEST_DUNE_KEY_TWO", host="localhost")
        self.finish()
        code, out, err = self.run_tool()
        self.assertEqual(code, 0, err)
        rows = self.table()
        self.assertEqual([(r["status"], r["dataset"]) for r in rows],
                         [("active", self.tokens["127.0.0.1"]), ("active", self.tokens["localhost"])])  # the players file's order
        self.assertEqual({r["steam_id"] for r in rows}, {SID_A})
        self.assertNotIn("DISPUTED", out + err)
        self.assertNotIn("same Steam id", err)  # nothing to warn about
        self.assertIn("2 link rows written", out)
        links = hosted_pilot.Links(rows, b"k" * 32)  # the pilot serves both to that one player, in that order
        self.assertEqual(links.flags, [])
        self.assertEqual(list(links.active.values()), [[self.tokens["127.0.0.1"], self.tokens["localhost"]]])

    def test_one_dataset_that_two_steam_ids_resolve_to_is_disputed_on_every_row(self):
        self.add("127.0.0.1", "Tester")  # SID_A
        self.add("localhost", "Tester Two", "TEST_DUNE_KEY_TWO", host="localhost")  # SID_B
        self.rows[1]["file"] = self.rows[0]["file"]  # a damaged index: both folders name one dataset
        self.tokens["localhost"] = self.rows[0]["file"]
        self.finish()
        code, out, err = self.run_tool()
        self.assertEqual(code, 0, err)
        rows = self.table()
        self.assertEqual({r["status"] for r in rows}, {"disputed"})
        self.assertEqual({r["steam_id"] for r in rows}, {SID_A, SID_B})
        self.assertTrue(all("DISPUTED" in r["note"] for r in rows))
        self.assertTrue(all("localhost" not in r["note"] and "127.0.0.1" not in r["note"] for r in rows))  # the note names no folder
        self.assertIn("localhost: DISPUTED, frozen", out)
        self.assertIn("for the same dataset", err)
        self.assertIn("2 marked disputed", out)
        links = hosted_pilot.Links(rows, b"k" * 32)  # and the pilot shows neither claimant anything
        self.assertEqual(links.active, {})
        self.assertTrue(links.flags)

    def test_two_folders_for_the_same_steam_id_and_the_same_dataset_are_one_row(self):
        self.fake.platforms["502"] = {"platform_id": SID_A, "platform_name": "Steam"}
        self.add("127.0.0.1", "Tester")
        self.add("localhost", "Tester Two", "TEST_DUNE_KEY_TWO", host="localhost")
        self.rows[1]["file"] = self.rows[0]["file"]
        self.finish()
        code, out, err = self.run_tool()
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.table()), 1)
        self.assertIn("127.0.0.1 and localhost: both point at the same dataset under the same Steam id", err)  # warned, by folder names only
        self.assertNotIn(SID_A, out + err)

    def test_a_key_variable_shared_with_another_console_is_not_used_even_if_that_folder_is_not_wanted(self):
        self.add("127.0.0.1", "Tester")
        other = os.path.join(self.root, "localhost")  # not in the players file, but it sets the same keyEnv for another host
        os.makedirs(other)
        with open(os.path.join(other, "server.json"), "w", encoding="utf-8") as f:
            json.dump({"source": "api", "url": self.fake.url.replace("127.0.0.1", "localhost"), "character": "X", "keyEnv": "TEST_DUNE_KEY"}, f)
        self.finish(["127.0.0.1"])
        code, _, err = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIn("also set for another host", err)
        self.assertEqual(self.fake.requests, [])  # the key went nowhere

    def test_a_dataset_that_is_stale_missing_or_revoked_is_not_linked(self):
        self.add("127.0.0.1", "Tester")
        self.add("localhost", "Other", "TEST_DUNE_KEY_TWO", host="localhost")
        self.rows[0]["fp"] = "0" * 32  # built for someone else
        self.finish()
        code, out, err = self.run_tool()
        self.assertEqual(code, 0, err)
        self.assertEqual([r["dataset"] for r in self.table()], [self.tokens["localhost"]])
        self.assertIn("127.0.0.1: the dataset in index.json was built for a different console or character", err)
        self.assertEqual([p.split("?")[0] for _, p in self.fake.requests if "501" in p], [])  # no console call for it
        # revoked
        os.remove(os.path.join("data", "hosted-links.json"))
        self.rows[0]["fp"] = build_hosted.fingerprint(json.load(open(os.path.join(self.root, "127.0.0.1", "server.json"))))
        self.finish()
        with open(os.path.join("data", "hosted-revoked.json"), "w", encoding="utf-8") as f:
            json.dump({"revoked": [self.tokens["127.0.0.1"]]}, f)
        code, out, err = self.run_tool()
        self.assertEqual(code, 0, err)
        self.assertIn("deleted their data", err)
        self.assertEqual([r["dataset"] for r in self.table()], [self.tokens["localhost"]])
        # not in index.json at all
        os.remove(os.path.join("data", "hosted-links.json"))
        self.rows.pop(0)
        self.finish(["127.0.0.1", "localhost"])
        code, out, err = self.run_tool()
        self.assertIn("127.0.0.1: no dataset for this folder in index.json", err)

    def state_file(self, **value):
        path = os.path.join("data", "hosted-revoked.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(dict({"revoked": []}, **value), f)
        return path

    def test_a_folder_marked_revoked_in_the_index_is_not_linked_by_label_or_fingerprint(self):
        self.add("127.0.0.1", "Tester")
        self.add("localhost", "Other", "TEST_DUNE_KEY_TWO", host="localhost")
        self.rows[0]["revoked"] = True  # by label (and its own fingerprint)
        self.finish()
        code, out, err = self.run_tool()
        self.assertEqual(code, 0, err)
        self.assertEqual([r["dataset"] for r in self.table()], [self.tokens["localhost"]])
        self.assertIn("127.0.0.1: index.json marks this server folder revoked", err)
        self.assertEqual([p for _, p in self.fake.requests if "501" in p], [])  # no console call for it
        self.assertNotIn(SID_A, out + err)
        # by fingerprint: the folder's label changed, the console and character did not
        os.remove(os.path.join("data", "hosted-links.json"))
        self.rows[0] = {"label": "some-old-folder", "file": token(), "fp": self.rows[0]["fp"], "revoked": True}
        self.rows.append({"label": "127.0.0.1", "file": self.tokens["127.0.0.1"], "fp": self.rows[0]["fp"]})
        self.finish(["127.0.0.1", "localhost"])
        code, out, err = self.run_tool()
        self.assertEqual([r["dataset"] for r in self.table()], [self.tokens["localhost"]])
        self.assertIn("127.0.0.1: index.json marks this server folder revoked", err)

    def test_a_revoked_row_does_not_stop_the_other_rows_and_is_never_a_dataset(self):
        self.add("127.0.0.1", "Tester")
        self.rows.append({"label": "gone", "file": token(), "fp": "f" * 32, "revoked": True})
        self.finish(["127.0.0.1"])
        self.assertEqual(self.run_tool()[0], 0)
        self.assertNotIn("gone", make_links.read_index(self.hosted))
        self.assertEqual(len(self.table()), 1)

    def test_a_player_whose_steam_id_hashes_to_a_tombstone_is_never_linked(self):
        import hashlib
        pepper = "ab" * 32  # fake
        tomb = hashlib.sha256((pepper + ":" + SID_A).encode()).hexdigest()
        self.add("127.0.0.1", "Tester")
        self.add("localhost", "Tester Two", "TEST_DUNE_KEY_TWO", host="localhost")
        self.finish()
        self.state_file(pepper=pepper, tombstones=[tomb, "0" * 64], unknown_key={"x": 1})  # extra keys are ignored
        code, out, err = self.run_tool()
        self.assertEqual(code, 0, err)
        self.assertEqual([(r["steam_id"], r["dataset"]) for r in self.table()], [(SID_B, self.tokens["localhost"])])
        self.assertIn("127.0.0.1: this player deleted their data (the host's revoked list holds a tombstone", err)
        for shown in (out, err):
            self.assertNotIn(SID_A, shown)
            self.assertNotIn(tomb, shown)
        self.assertNotIn(SID_A, json.dumps(self.table()))

    def test_only_tombstones_with_the_right_pepper_count_and_an_older_state_file_still_works(self):
        import hashlib
        self.add("127.0.0.1", "Tester")
        self.finish()
        other = hashlib.sha256(("cd" * 32 + ":" + SID_A).encode()).hexdigest()  # made with another pepper
        self.state_file(pepper="ab" * 32, tombstones=[other])
        self.assertEqual(self.run_tool()[0], 0)
        self.assertEqual(len(self.table()), 1)
        os.remove(os.path.join("data", "hosted-links.json"))
        self.state_file()  # the older format: only "revoked"
        self.assertEqual(self.run_tool()[0], 0)
        self.assertEqual(len(self.table()), 1)
        os.remove(os.path.join("data", "hosted-links.json"))
        self.state_file(pepper="ab" * 32, tombstones=[])  # a pepper alone
        self.assertEqual(self.run_tool()[0], 0)

    def test_tombstones_without_a_usable_pepper_stop_the_run(self):
        self.add("127.0.0.1", "Tester")
        self.finish()
        for bad in ({"tombstones": ["0" * 64]}, {"pepper": "short", "tombstones": ["0" * 64]}, {"pepper": 5, "tombstones": ["0" * 64]},
                    {"pepper": "ab" * 32, "tombstones": "x"}):
            self.state_file(**bad)
            code, _, _ = self.run_tool()
            self.assertIn("tombstones but no usable pepper", str(code), bad)
        self.assertEqual(self.fake.requests, [])
        self.assertFalse(os.path.exists(os.path.join("data", "hosted-links.json")))

    def test_a_folder_that_is_not_a_console_is_skipped(self):
        folder = os.path.join(self.root, "somewhere")
        os.makedirs(folder)
        with open(os.path.join(folder, "server.json"), "w", encoding="utf-8") as f:
            json.dump({"source": "file"}, f)
        self.rows.append({"label": "somewhere", "file": token(), "fp": "x"})
        self.finish()
        code, _, err = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIn("somewhere: not a console (api) server", err)
        self.assertEqual(self.fake.requests, [])

    def test_a_console_that_refuses_the_profile_or_the_key_skips_the_player(self):
        self.add("127.0.0.1", "Tester")
        self.finish()
        self.fake.override["/api/players/501"] = (403, {"error": "no"})
        code, _, err = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIn("players:read", err)
        del self.fake.override["/api/players/501"]
        with mock.patch.dict(os.environ, {"TEST_DUNE_KEY": "wrong"}):
            code, out, err = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIn("127.0.0.1: no link made", err)
        self.assertNotIn(KEY, out + err)

    def test_the_pause_courtesy_and_the_limit_of_ten(self):
        self.add("127.0.0.1", "Tester")
        self.add("localhost", "Other", "TEST_DUNE_KEY_TWO", host="localhost")
        self.finish()
        pauses = []
        problems = []
        make_links.make(self.root, self.hosted, ["127.0.0.1", "localhost"], problems, pause=2.5, sleep=pauses.append)
        self.assertEqual(pauses, [2.5])  # between the two players, not before the first
        with open(self.players_file, "w", encoding="utf-8") as f:
            json.dump({"players": ["p%d" % n for n in range(11)]}, f)
        code, _, _ = self.run_tool()
        self.assertIn("at most 10 players", str(code))


class Files(Env):
    def test_the_table_is_only_written_under_data_and_never_over_an_existing_one(self):
        self.add("127.0.0.1", "Tester")
        self.finish()
        code, _, _ = self.run_tool("--out", os.path.join(self.work, "elsewhere.json"))
        self.assertIn("outside data/", str(code))
        self.assertFalse(os.path.exists(os.path.join(self.work, "elsewhere.json")))
        self.assertEqual(self.run_tool()[0], 0)
        first = self.table()
        with open(os.path.join("data", "hosted-links.json"), "w", encoding="utf-8") as f:
            json.dump({"links": first + [{"steam_id": SID_B, "dataset": token(), "status": "active", "note": "by hand"}]}, f)
        calls = len(self.fake.requests)
        code, _, _ = self.run_tool()
        self.assertIn("--replace", str(code))
        self.assertEqual(len(self.fake.requests), calls)  # refused before any console call
        self.assertEqual(len(self.table()), 2)  # the hand-made row is untouched
        self.assertEqual(self.run_tool("--replace")[0], 0)
        self.assertEqual(len(self.table()), 1)
        with open(os.path.join("data", "hosted-links.previous.json"), encoding="utf-8") as f:
            self.assertEqual(len(json.load(f)["links"]), 2)  # the old table is kept beside it

    def test_a_replace_run_reminds_the_operator_to_delete_the_previous_table(self):
        self.add("127.0.0.1", "Tester")
        self.finish()
        _, out, _ = self.run_tool()
        self.assertNotIn("REMINDER", out)  # a first run makes no previous table
        code, out, err = self.run_tool("--replace")
        self.assertEqual(code, 0, err)
        self.assertIn("REMINDER", out)
        self.assertIn("hosted-links.previous.json", out)
        self.assertIn("delete", out)
        self.assertNotIn(SID_A, out + err)
        self.assertTrue(os.path.exists(os.path.join("data", "hosted-links.previous.json")))  # never deleted for them

    def test_without_an_index_the_tool_stops_before_asking_the_console(self):
        self.add("127.0.0.1", "Tester")
        self.finish()
        os.remove(os.path.join(self.hosted, "index.json"))
        code, _, _ = self.run_tool()
        self.assertIn("run tools/build_hosted.py first", str(code))
        self.assertEqual(self.fake.requests, [])


class NoLeaks(Env):
    def test_no_steam_id_appears_in_any_output_or_in_any_file_of_the_project(self):
        self.add("127.0.0.1", "Tester")
        self.add("localhost", "Tester Two", "TEST_DUNE_KEY_TWO", host="localhost")
        self.add(self.second_console_folder(), "Other", "TEST_DUNE_KEY_THREE")
        self.fake.platforms["503"] = {"platform_id": SID_A + "9", "platform_name": "Steam"}  # a bad one: its text must not be echoed
        self.finish()
        code, out, err = self.run_tool()
        self.assertEqual(code, 0, err)
        shown = out + err
        for sid in (SID_A, SID_B, SID_A + "9", "7656119"):
            self.assertNotIn(sid, shown)
        self.assertNotIn("ends", shown)  # not even the end of an id, unless asked for
        self.assertNotIn(KEY, shown)
        self.assertIn("2 link rows written", out)
        # the one file that holds ids is the table, under data/
        holders = []
        for where, _, names in os.walk(self.work):
            for name in names:
                with open(os.path.join(where, name), encoding="utf-8", errors="replace") as f:
                    if SID_A in f.read():
                        holders.append(os.path.relpath(os.path.join(where, name), self.work))
        self.assertEqual(holders, [os.path.join("data", "hosted-links.json")])
        # the project's own committed files never hold one
        for name in ("README.md", "CHANGELOG.md"):
            with open(os.path.join(ROOT, name), encoding="utf-8", errors="replace") as f:
                self.assertNotIn(SID_A, f.read(), name)
        for top in ("tools", "tests", "docs", "portal"):
            for where, dirs, names in os.walk(os.path.join(ROOT, top)):
                dirs[:] = [d for d in dirs if d not in ("__pycache__", "node_modules")]
                for name in names:
                    if name.endswith((".py", ".md", ".js", ".mjs", ".json", ".html", ".css", ".txt")):
                        with open(os.path.join(where, name), encoding="utf-8", errors="replace") as f:
                            self.assertNotIn(SID_A, f.read(), name)

    def test_show_tail_says_only_the_last_four_digits(self):
        self.add("127.0.0.1", "Tester")
        self.finish()
        code, out, err = self.run_tool("--show-tail")
        self.assertEqual(code, 0, err)
        self.assertIn("127.0.0.1: linked (Steam id ends %s)" % TAIL_A, out)
        self.assertNotIn(SID_A, out + err)
        self.assertNotIn(SID_A[:-4], out + err)

    def test_every_message_is_scrubbed_of_long_numbers(self):
        self.assertEqual(make_links.scrub("x " + SID_A + " y 12345 z"), "x <number> y 12345 z")

    def test_a_console_error_that_carries_an_id_is_scrubbed(self):
        self.add("127.0.0.1", "Tester")
        self.finish()
        with mock.patch.object(make_links, "resolve", return_value=(None, "odd answer for " + SID_A)):
            code, out, err = self.run_tool()
        self.assertEqual(code, 1)
        self.assertNotIn(SID_A, out + err)
        self.assertIn("<number>", err)


class _Fake:
    """A console object that answers the profile route from the fake console, for platform_of on its own."""

    def __init__(self, fake):
        self.fake = fake

    def get(self, path):
        return 200, {"player": dict(__import__("fake_console").TAB_ROUTES[""]["player"], actor_id="501", **self.fake.platforms["501"])}


if __name__ == "__main__":
    unittest.main()
