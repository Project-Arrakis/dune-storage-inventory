"""The collector (tools/hosted_collector.py), the spool (tools/hosted_spool.py) and the key helper (tools/encrypt_console_key.py).

Everything runs against the fake console on a loopback port and a stand-in for the `age` program (tests/fake_age.py). Nothing
reaches a real console. Every Steam id and every secret-shaped text is built from parts so no public-safety scan reads it as real.
"""
import argparse, contextlib, io, json, os, re, secrets, shutil, stat, subprocess, sys, tempfile, threading, time, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import build_hosted, console_api, encrypt_console_key, fake_age, fake_console, hosted_collector, hosted_pilot, hosted_spool  # noqa: E402
from fake_console import KEY, FakeConsole  # noqa: E402
from tool_prerequisites import needs  # noqa: E402

SID_A = "7656119" + "0000000411"
SID_B = "7656119" + "0000000422"
SID_C = "7656119" + "0000000433"
AGE = [sys.executable, "-I", os.path.join(HERE, "fake_age.py")]
IDENTITY = "AGE-SECRET-KEY-" + "FAKE-FOR-TESTS-ONLY"
OTHER_IDENTITY = "AGE-SECRET-KEY-" + "SOME-OTHER-IDENTITY"


def line(sid, now=None):
    return hosted_spool.line_for(sid, now or time.time())


def tab(actor, name, character_bases, vehicles, guild=None):
    """One character's own answers for the routes that carry its tabs: its own rows, and rows of the other character marked as
    only a co-owner's, which a hosted dataset must never keep."""
    profile = {"capabilities": {"inventory": True}, "player": {"actor_id": actor, "character_name": name, "map": "HaggaBasin",
                                                               "platform_name": "Steam", "online_status": "Offline", "faction": "Atreides",
                                                               "faction_assigned": True, **({"guild": guild} if guild else {})}}
    return {"": profile,
            "bases": {"capabilities": {"bases": True}, "rows": character_bases},
            "vehicles": {"capabilities": {"vehicles": True}, "rows": vehicles}}


def base_row(base_id, name, relationship="Owner"):
    return {"base_id": str(base_id), "name": name, "base_type": "Fief", "relationship": relationship, "map": "HaggaBasin",
            "partition_id": 1, "partitionMap": "Survival_1", "piece_count": 10, "x": 100, "y": 200}


def vehicle_row(name, relationship="Owner"):
    return {"id": "NOT-COPIED", "name": name, "type": "Buggy", "owner": "someone", "relationship": relationship, "condition_percent": 80,
            "map": "HaggaBasin", "x": 1, "y": 2}


class Rig:
    """A collector with everything around it: folders, a fake console with two characters, an age identity and an encrypted key."""

    def __init__(self, test, key=KEY, key_text=None, identity=IDENTITY, players=True, **override):
        self.test = test
        self.work = tempfile.mkdtemp()
        test.addCleanup(shutil.rmtree, self.work, True)
        for name in ("datasets", "links", "spool", "workdir", "keys", "ident"):
            os.mkdir(os.path.join(self.work, name))
        self.datasets, self.spool, self.workdir = (os.path.join(self.work, n) for n in ("datasets", "spool", "workdir"))
        self.links = os.path.join(self.work, "links", "hosted-links.json")
        self.state = os.path.join(self.work, "revoked.json")
        self.write_state({"revoked": []})
        self.fake = FakeConsole()
        test.addCleanup(self.fake.close)
        self.fake.tabs = True
        self.fake.players = [("101", "Aaa"), ("102", "Bbb")] if players else []
        self.fake.platforms = {"101": {"platform_id": SID_A, "platform_name": "Steam"}, "102": {"platform_id": SID_B, "platform_name": "Steam"}}
        self.fake.bases = [
            {"base_id": 5, "name": "BaseAaa", "map": "HaggaBasin", "owner_name": "Aaa", "partition_id": 1, "partitionMap": "Survival_1",
             "shared_with": [{"name": "Bbb"}]},
            {"base_id": 8, "name": "BaseBbb", "map": "HaggaBasin", "owner_name": "Bbb", "partition_id": 1, "partitionMap": "Survival_1"}]
        self.fake.rosters = {5: [("101", 1), ("102", 2)], 8: [("102", 1)]}
        patch = mock.patch.dict(fake_console.BOXES, {5: [{"placeableId": "987601", "name": "BoxAaa", "typeName": "Medium Storage",
                                                         "items": [{"templateId": "OilAaa", "quantity": 12}]}],
                                                    8: [{"placeableId": "987700", "name": "BoxBbb", "typeName": "Medium Storage",
                                                         "items": [{"templateId": "SpiceBbb", "quantity": 9}]}]})
        patch.start()
        test.addCleanup(patch.stop)
        patch = mock.patch.dict(fake_console.SLOTS, {"987601": [{"templateId": "OilAaa", "quantity": 12, "qualityLevel": 0}],
                                                    "987700": [{"templateId": "SpiceBbb", "quantity": 9, "qualityLevel": 0}]})
        patch.start()
        test.addCleanup(patch.stop)
        self.fake.actor_tabs = {
            "101": tab("101", "Aaa", [base_row(5, "BaseAaa"), base_row(8, "BaseBbb", "Co-owner")],
                       [vehicle_row("VehAaa"), vehicle_row("VehBbb", "Co-owner")], guild="Example Guild"),
            "102": tab("102", "Bbb", [base_row(8, "BaseBbb"), base_row(5, "BaseAaa", "Co-owner")],
                       [vehicle_row("VehBbb"), vehicle_row("VehAaa", "Co-owner")])}
        self.identity_path = os.path.join(self.work, "ident", "collector.identity")
        with open(self.identity_path, "w", encoding="utf-8") as f:
            f.write("# made for the tests\n" + identity + "\n")
        os.chmod(self.identity_path, 0o400)
        self.key_path = os.path.join(self.work, "keys", "console-key.age")
        plain = (key if key_text is None else key_text).encode("ascii")
        recipient = fake_age.recipient_for("# made for the tests\n" + IDENTITY + "\n")
        done = subprocess.run(AGE + ["-r", recipient], input=plain, capture_output=True)
        with open(self.key_path, "wb") as f:
            f.write(done.stdout)
        self.config_path = os.path.join(self.work, "collector.json")
        with open(self.config_path, "w", encoding="utf-8") as f:
            json.dump({"url": self.fake.url}, f)
        self.args = argparse.Namespace(config=self.config_path, key_file=self.key_path, identity=self.identity_path,
                                       datasets=self.datasets, links=self.links, state=self.state, spool=self.spool, workdir=self.workdir,
                                       pause=0.0, max_reads=400, max_builds=3, max_players=500, refresh_hours=0, max_seconds=300, max_slow_seconds=180)
        for name, value in override.items():
            setattr(self.args, name, value)
        self.logbuf, self.sleeps, self.now = io.StringIO(), [], time.time()
        self.collector = None

    def write_state(self, value):
        with open(self.state, "w", encoding="utf-8") as f:
            json.dump(value, f)

    def start(self):
        self.collector = hosted_collector.build_collector(self.args, log=hosted_collector.Log(self.logbuf), find=lambda: AGE,
                                                          sleep=self.sleeps.append, clock=lambda: self.now)
        self.test.addCleanup(lambda: self.collector.lock_fd is not None and os.close(self.collector.lock_fd))
        return self.collector

    def ask(self, *sids, raw=()):
        with open(os.path.join(self.spool, hosted_spool.FILE), "ab") as f:
            for sid in sids:
                f.write(line(sid, self.now))
            for chunk in raw:
                f.write(chunk)

    def run(self):
        return (self.collector or self.start()).run_once()

    def rows(self):
        try:
            with open(self.links, encoding="utf-8") as f:
                return json.load(f)["links"]
        except FileNotFoundError:
            return []

    def dataset_texts(self):
        out = {}
        for row in self.rows():
            with open(os.path.join(self.datasets, row["dataset"]), encoding="utf-8") as f:
                out[row["steam_id"]] = f.read()
        return out

    def every_file_text(self):
        """Every byte the collector, the spool and the tests' folders hold, plus the log: where a secret could have been left."""
        texts = [self.logbuf.getvalue().encode("utf-8")]
        for folder, _, files in os.walk(self.work):
            for name in files:
                if folder == os.path.join(self.work, "keys"):
                    continue  # the encrypted key file is meant to be there
                with open(os.path.join(folder, name), "rb") as f:
                    texts.append(f.read())
        return b"\n".join(texts)


class Through(unittest.TestCase):
    """The two-player leak test, through the collector's own path from a request to a dataset the portal serves."""

    def setUp(self):
        self.rig = Rig(self)

    def test_two_players_each_get_their_own_dataset_and_never_a_trace_of_the_other(self):
        rig = self.rig
        rig.ask(SID_A, SID_B)
        counts = rig.run()
        self.assertEqual((counts["built"], counts["waiting"]), (2, 0), rig.logbuf.getvalue())
        texts = rig.dataset_texts()
        self.assertEqual(sorted(texts), sorted([SID_A, SID_B]))
        other = {SID_A: ["Bbb", "BaseBbb", "VehBbb", "BoxBbb", "SpiceBbb", "Friend One"], SID_B: ["Aaa", "BaseAaa", "VehAaa", "BoxAaa", "OilAaa", "Friend One"]}
        mine = {SID_A: ["Aaa", "BaseAaa", "VehAaa"], SID_B: ["Bbb", "BaseBbb", "VehBbb"]}
        for sid, text in texts.items():
            for word in mine[sid]:
                self.assertIn(word, text, word)
            for word in other[sid]:
                self.assertNotIn(word, text, word)
            for sid_all in (SID_A, SID_B):
                self.assertNotIn(sid_all, text)
            for marker in ("NOT-COPIED", "platform", "actor_id"):
                self.assertNotIn(marker, text)
            self.assertEqual(build_hosted.forbidden_keys(json.loads(text)), [])
            self.assertIsNone(json.loads(text)["person"])

    def test_the_portal_serves_each_player_only_their_own_file_from_what_the_collector_wrote(self):
        rig = self.rig
        rig.ask(SID_A, SID_B)
        rig.run()
        app = hosted_pilot.Pilot(rig.datasets, rig.links, rig.state, "https://portal.example.test")
        for sid, mine, other in ((SID_A, "BaseAaa", "BaseBbb"), (SID_B, "BaseBbb", "BaseAaa")):
            bodies = app.player_datasets(app.player_for(sid))
            self.assertEqual(len(bodies), 1)
            self.assertIsNotNone(bodies[0])
            self.assertIn(mine, bodies[0].decode())
            self.assertNotIn(other, bodies[0].decode())
        self.assertEqual(app.flags(), [])  # no frozen row, no ignored row, no file that no row names

    def test_a_row_and_a_file_are_made_in_the_places_the_portal_reads_with_the_modes_it_needs(self):
        rig = self.rig
        rig.ask(SID_A)
        rig.run()
        (row,) = rig.rows()
        self.assertEqual(set(row), {"steam_id", "dataset", "status", "note"})
        self.assertRegex(row["dataset"], r"[0-9a-f]{32}\.json")
        self.assertEqual(row["status"], "active")
        self.assertEqual(os.listdir(rig.datasets), [row["dataset"]])
        if os.name != "nt":
            for path in (os.path.join(rig.datasets, row["dataset"]), rig.links):
                self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o640)
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(rig.workdir, hosted_collector.STATE_FILE)).st_mode), 0o600)
        self.assertEqual([n for n in os.listdir(rig.datasets) if n.startswith(".tmp")], [])

    def test_every_request_the_console_saw_was_a_get(self):
        rig = self.rig
        rig.ask(SID_A, SID_B)
        rig.run()
        self.assertTrue(rig.fake.requests)
        self.assertEqual({method for method, _ in rig.fake.requests}, {"GET"})

    def test_a_player_with_several_characters_gets_several_datasets_under_one_steam_id(self):
        rig = self.rig
        rig.fake.players.append(("103", "Aaa Alt"))
        rig.fake.platforms["103"] = {"platform_id": SID_A, "platform_name": "Steam"}
        rig.fake.bases.append({"base_id": 9, "name": "BaseAlt", "map": "HaggaBasin", "owner_name": "Aaa Alt", "partition_id": 1, "partitionMap": "Survival_1"})
        rig.fake.rosters[9] = [("103", 1)]
        rig.ask(SID_A)
        rig.run()
        self.assertEqual([r["steam_id"] for r in rig.rows()], [SID_A, SID_A])
        self.assertEqual(len({r["dataset"] for r in rig.rows()}), 2)

    def test_a_player_not_on_the_server_gets_nothing_and_is_not_asked_about_again_for_a_while(self):
        rig = self.rig
        rig.ask(SID_C)
        counts = rig.run()
        self.assertEqual((counts["built"], counts["dropped"], counts["waiting"]), (0, 1, 0))
        self.assertEqual(rig.rows(), [])
        seen = len(rig.fake.requests)
        rig.ask(SID_C)
        counts = rig.run()
        self.assertEqual(len(rig.fake.requests), seen)  # the negative cache: no console read at all
        self.assertEqual(counts["kept"], 0)
        rig.now += hosted_collector.NEGATIVE["missing"] + 5
        rig.ask(SID_C)
        self.assertEqual(rig.run()["kept"], 1)  # tried again after it expires

    def test_a_character_with_no_base_in_a_sietch_is_built_without_storage_not_looped_on(self):
        """Issue 92: a character without a base still has skills, currency and the rest; the dataset holds no storage."""
        rig = self.rig
        rig.fake.bases = [b for b in rig.fake.bases if b["owner_name"] != "Aaa"]
        rig.ask(SID_A)
        for _ in range(3):
            rig.run()
        self.assertEqual(len(rig.rows()), 1)
        self.assertEqual(rig.collector.queue, [])
        text = open(os.path.join(rig.datasets, rig.rows()[0]["dataset"]), encoding="utf-8").read()
        self.assertNotIn("OilAaa", text)
        self.assertNotIn("BoxAaa", text)

    def test_a_name_that_now_belongs_to_another_character_is_refused(self):
        rig = self.rig
        rig.fake.players[0] = ("101", "Aaa")
        rig.run()  # starts the collector
        rig.collector.listing = {"101": "Bbb"}  # the listing is stale: character 101 was renamed to Bbb's name on the console
        rig.collector.listing_at = rig.now
        rig.collector.profiles = {"101": (rig.collector.hash_of(SID_A), rig.now)}
        rig.ask(SID_A)
        rig.run()
        self.assertEqual(rig.rows(), [])


class Pinned(unittest.TestCase):
    """The operator's rule: a character is the viewer's only through the Steam id the collector matched to its actor id; every later
    read goes to that actor id (or must show it), and a name is only a search term."""

    SID_OTHER = "7656119" + "0000000499"

    def add_namesake(self, rig, steam=SID_C):
        """A second character named Aaa (actor 103) with its own Steam id, base, vehicle and guild."""
        rig.fake.players.append(("103", "Aaa"))
        rig.fake.platforms["103"] = {"platform_id": steam, "platform_name": "Steam"}
        rig.fake.bases.append({"base_id": 9, "name": "BaseCcc", "map": "HaggaBasin", "owner_name": "Aaa", "partition_id": 1,
                               "partitionMap": "Survival_1"})
        rig.fake.rosters[9] = [("103", 1)]
        rig.fake.actor_tabs["103"] = tab("103", "Aaa", [base_row(9, "BaseCcc")], [vehicle_row("VehCcc")], guild="Other Guild")
        patch = mock.patch.dict(fake_console.BOXES, {9: [{"placeableId": "987800", "name": "BoxCcc", "typeName": "Medium Storage",
                                                         "items": [{"templateId": "OreCcc", "quantity": 3}]}]})
        patch.start()
        self.addCleanup(patch.stop)
        patch = mock.patch.dict(fake_console.SLOTS, {"987800": [{"templateId": "OreCcc", "quantity": 3, "qualityLevel": 0}]})
        patch.start()
        self.addCleanup(patch.stop)

    def actor_paths(self, rig):
        return [p for _, p in rig.fake.requests if p.startswith("/api/players/") and not p.startswith("/api/players/search")]

    def test_two_characters_of_one_name_and_different_steam_ids_never_cross(self):
        rig = Rig(self)
        self.add_namesake(rig)
        rig.ask(SID_A, SID_C)
        counts = rig.run()
        self.assertEqual(counts["built"], 2, rig.logbuf.getvalue())
        texts = rig.dataset_texts()
        self.assertEqual(sorted(texts), sorted([SID_A, SID_C]))
        for sid, mine, other in ((SID_A, ("VehAaa", "BaseAaa", "OilAaa", "Example Guild"), ("VehCcc", "BaseCcc", "OreCcc", "Other Guild")),
                                 (SID_C, ("VehCcc", "BaseCcc", "OreCcc", "Other Guild"), ("VehAaa", "BaseAaa", "OilAaa", "Example Guild"))):
            for word in mine:
                self.assertIn(word, texts[sid], word)
            for word in other:
                self.assertNotIn(word, texts[sid], word)

    def test_a_later_lookup_that_answers_with_another_actor_of_the_same_name_changes_nothing(self):
        """SRV-01: the second and third searches for the name (tabs, status) answer with the namesake's row only. The dataset stays
        the viewer's, and nothing of the namesake is read."""
        rig = Rig(self)
        self.add_namesake(rig, steam=self.SID_OTHER)
        real = hosted_collector.Reader.get
        searches = []

        def get(reader, path, params=None):
            if path == "/api/players/search" and params and params.get("q") == "Aaa":
                searches.append(1)
                if len(searches) > 1:
                    return 200, {"capabilities": {"players": True}, "rows": [
                        {"actor_id": "103", "character_name": "Aaa", "online_status": "Online", "last_seen": "2030-01-01 00:00:00+00"}]}
            return real(reader, path, params)

        rig.ask(SID_A)
        with mock.patch.object(hosted_collector.Reader, "get", get):
            counts = rig.run()
        self.assertGreaterEqual(len(searches), 3)  # the guard, the tabs and the status each searched
        self.assertEqual(counts["built"], 1, rig.logbuf.getvalue())
        (row,) = rig.rows()
        text = self.read(rig, row)
        for word in ("VehAaa", "BaseAaa", "OilAaa"):
            self.assertIn(word, text)
        for word in ("VehCcc", "BaseCcc", "OreCcc", "Other Guild", "2030"):
            self.assertNotIn(word, text)
        self.assertEqual([p for p in self.actor_paths(rig) if p.count("/") > 3 and p.split("/")[3] not in ("101", "102")], [])  # no tab read for the namesake
        self.assertNotIn('"online": true', text)  # the namesake's row said Online

    def test_a_search_that_holds_only_the_namesake_gives_no_tabs_of_the_namesake(self):
        """The same, at the console_api door: the row of another actor is never used, and the reads go to the pinned actor's routes."""
        rig = Rig(self)
        self.add_namesake(rig, steam=self.SID_OTHER)
        rig.fake.players = [("103", "Aaa"), ("101", "Aaa")]  # both match; the pinned id is the one that counts
        reader = console_api.Console(rig.fake.url, KEY, allow_http=True, sleep=lambda s: None)
        mine = console_api.portal_player(reader, "Aaa", actor_id="101")["player"]
        self.assertEqual([v["name"] for v in mine["vehicles"]], ["VehAaa"])
        theirs = console_api.portal_player(reader, "Aaa", actor_id="103")["player"]
        self.assertEqual([v["name"] for v in theirs["vehicles"]], ["VehCcc"])
        self.assertIsNone(console_api.portal_player(reader, "Aaa"))  # without an id the shared name still reads nothing

    def test_a_profile_answered_for_another_actor_is_not_used(self):
        rig = Rig(self)
        rig.fake.actor_tabs["101"][""]["player"]["actor_id"] = "103"
        rig.fake.platforms = {}  # the fake would write the right id into the profile; leave the wrong one in place
        reader = console_api.Console(rig.fake.url, KEY, allow_http=True, sleep=lambda s: None)
        notes = []
        self.assertIsNone(console_api.portal_player(reader, "Aaa", notes.append, actor_id="101"))
        self.assertTrue(any("different character" in n for n in notes), notes)

    # ---- issue 267: the guild is the pinned character's own, never the one a name search happens to hold ----

    GUILD_NAME = "Example Guild"

    def guilds(self, guilds, members):
        """The console's guild list (search answers) and each guild's member rows, for one test."""
        patch = mock.patch.object(fake_console, "GUILDS", guilds)
        patch.start()
        self.addCleanup(patch.stop)
        patch = mock.patch.dict(fake_console.GUILD_MEMBERS_BY_GUILD, members, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def guild_of(self, rig, actor="101", name="Aaa"):
        reader = console_api.Console(rig.fake.url, KEY, allow_http=True, sleep=lambda s: None)
        notes = []
        tabs = console_api.portal_player(reader, name, notes.append, actor_id=actor)
        return tabs["player"].get("guild"), notes

    def test_two_guilds_of_one_name_only_the_one_that_holds_the_pinned_actor_is_used(self):
        rig = Rig(self)
        self.guilds([{"guild_id": "90", "guild_name": self.GUILD_NAME, "member_count": 7},
                     {"guild_id": "91", "guild_name": self.GUILD_NAME, "member_count": 2}],
                    {"90": [{"character_name": "Stranger One", "player_id": "900", "role_id": 1}],
                     "91": [{"character_name": "Aaa", "player_id": "101", "role_id": 1},
                            {"character_name": "Friend Two", "player_id": "555", "role_id": 3}]})
        guild, notes = self.guild_of(rig)
        self.assertEqual(guild, {"name": self.GUILD_NAME, "membershipCount": 2,
                                 "members": [{"name": "Aaa"}, {"name": "Friend Two"}]}, notes)
        self.assertNotIn("Stranger One", json.dumps(guild))

    def test_a_search_that_holds_only_another_guild_of_the_same_name_gives_no_count_and_no_member(self):
        rig = Rig(self)
        self.guilds([{"guild_id": "90", "guild_name": self.GUILD_NAME, "member_count": 7}],
                    {"90": [{"character_name": "Stranger One", "player_id": "900", "role_id": 1}]})
        guild, notes = self.guild_of(rig)
        self.assertEqual(guild, {"name": self.GUILD_NAME}, notes)  # the name is the pinned profile's own; nothing else of that guild
        self.assertTrue(any("was shown to hold your character" in n for n in notes), notes)

    def test_a_member_list_that_does_not_name_the_actor_or_names_no_ids_gives_the_name_alone(self):
        rig = Rig(self)
        for rows in ([{"character_name": "Aaa", "role_id": 1}],  # a key that may not see ids: a name is never a link
                     [{"character_name": "Aaa", "player_id": "NOT-COPIED", "role_id": 1}],
                     [{"character_name": "Aaa", "player_id": "1010", "role_id": 1}, {"character_name": "Aaa", "player_id": "10", "role_id": 3}]):
            self.guilds([{"guild_id": "90", "guild_name": self.GUILD_NAME, "member_count": 7}], {"90": rows})
            self.assertEqual(self.guild_of(rig)[0], {"name": self.GUILD_NAME}, rows)

    def test_the_guild_is_also_found_by_the_controller_or_account_id_of_the_pinned_profile(self):
        rig = Rig(self)
        rig.fake.actor_tabs["101"][""]["player"].update({"player_controller_id": "7001", "account_id": "8001"})
        for ident in ("7001", "8001"):
            self.guilds([{"guild_id": "90", "guild_name": self.GUILD_NAME, "member_count": 4}],
                        {"90": [{"character_name": "Aaa", "player_id": ident, "role_id": 1}]})
            self.assertEqual(self.guild_of(rig)[0], {"name": self.GUILD_NAME, "membershipCount": 4, "members": [{"name": "Aaa"}]}, ident)
        # a zero id, which the console writes for "none", is never an id of the character
        rig.fake.actor_tabs["101"][""]["player"]["player_controller_id"] = "0"
        self.guilds([{"guild_id": "90", "guild_name": self.GUILD_NAME, "member_count": 4}],
                    {"90": [{"character_name": "Aaa", "player_id": "0", "role_id": 1}]})
        self.assertEqual(self.guild_of(rig)[0], {"name": self.GUILD_NAME})

    def test_two_guilds_that_both_hold_the_actor_are_not_guessed_between(self):
        rig = Rig(self)
        self.guilds([{"guild_id": "90", "guild_name": self.GUILD_NAME, "member_count": 7},
                     {"guild_id": "91", "guild_name": self.GUILD_NAME, "member_count": 2}],
                    {"90": [{"character_name": "Aaa", "player_id": "101", "role_id": 1}],
                     "91": [{"character_name": "Aaa", "player_id": "101", "role_id": 1}]})
        self.assertEqual(self.guild_of(rig)[0], {"name": self.GUILD_NAME})

    def test_a_failing_member_read_or_search_gives_the_name_alone(self):
        rig = Rig(self)
        self.guilds([{"guild_id": "90", "guild_name": self.GUILD_NAME, "member_count": 7}], {})  # no member route for it: 404
        self.assertEqual(self.guild_of(rig)[0], {"name": self.GUILD_NAME})
        rig.fake.override["/api/guilds?q=Example+Guild"] = (503, {})
        self.assertEqual(self.guild_of(rig)[0], {"name": self.GUILD_NAME})

    def same_name_guilds(self, count, holder, extra=None):
        """`count` guilds of one name, the viewer (101) in the one numbered `holder` (1-based), each with its own member list."""
        guilds = [{"guild_id": str(90 + n), "guild_name": self.GUILD_NAME, "member_count": 10 + n} for n in range(1, count + 1)]
        members = {str(90 + n): [{"character_name": "Stranger %d" % n, "player_id": "%d" % (900 + n), "role_id": 1}] for n in range(1, count + 1)}
        members[str(90 + holder)] = [{"character_name": "Aaa", "player_id": "101", "role_id": 1}]
        self.guilds(guilds + (extra or []), members)

    def member_reads(self, rig):
        return [p for _, p in rig.fake.requests if p.startswith("/api/guilds/") and p.endswith("/members")]

    def test_more_than_five_guilds_of_the_name_give_the_name_alone_and_read_no_member_list(self):
        for holder in (1, 6):
            rig = Rig(self)
            self.same_name_guilds(6, holder)
            self.assertEqual(self.guild_of(rig)[0], {"name": self.GUILD_NAME}, holder)
            self.assertEqual(self.member_reads(rig), [], holder)  # decided before any list is read
        rig = Rig(self)
        self.same_name_guilds(5, 5)  # five are looked at, and the viewer's is the fifth
        self.assertEqual(self.guild_of(rig)[0], {"name": self.GUILD_NAME, "membershipCount": 15, "members": [{"name": "Aaa"}]})
        self.assertEqual(len(self.member_reads(rig)), 5)

    def test_a_guild_of_the_name_that_cannot_be_asked_about_gives_the_name_alone(self):
        """A candidate with no usable id is not skipped: the one that could be checked must not stand for the viewer's guild."""
        for bad in ({"guild_id": "x1", "guild_name": self.GUILD_NAME, "member_count": 9},
                    {"guild_id": None, "guild_name": self.GUILD_NAME, "member_count": 9}):
            rig = Rig(self)
            self.same_name_guilds(1, 1, extra=[bad])
            self.assertEqual(self.guild_of(rig)[0], {"name": self.GUILD_NAME}, bad)

    def test_a_candidate_whose_member_list_fails_beside_one_that_holds_the_actor_gives_the_name_alone(self):
        rig = Rig(self)
        self.same_name_guilds(2, 1)
        del fake_console.GUILD_MEMBERS_BY_GUILD["92"]  # the second guild's member route answers 404
        self.assertEqual(self.guild_of(rig)[0], {"name": self.GUILD_NAME})

    def test_a_search_that_came_back_full_may_be_missing_the_viewers_guild_and_gives_the_name_alone(self):
        rig = Rig(self)
        others = [{"guild_id": str(500 + n), "guild_name": "%s %d" % (self.GUILD_NAME, n), "member_count": 1}
                  for n in range(console_api.GUILD_SEARCH_CAP - 1)]  # other names that contain this one: the search answers them too
        self.same_name_guilds(1, 1, extra=others)
        self.assertEqual(self.guild_of(rig)[0], {"name": self.GUILD_NAME})
        self.assertEqual(self.member_reads(rig), [])

    def test_a_guild_the_search_lists_twice_is_one_candidate(self):
        rig = Rig(self)
        self.guilds([{"guild_id": "91", "guild_name": self.GUILD_NAME, "member_count": 2},
                     {"guild_id": "0091", "guild_name": self.GUILD_NAME, "member_count": 2}],
                    {"91": [{"character_name": "Aaa", "player_id": "101", "role_id": 1}]})
        self.assertEqual(self.guild_of(rig)[0], {"name": self.GUILD_NAME, "membershipCount": 2, "members": [{"name": "Aaa"}]})

    def test_a_guild_read_that_raises_leaves_the_tabs_and_gives_the_name_alone(self):
        """A transport error, an oversized answer or an endless 429 is a ConsoleError: it must cost the guild's count, not every tab."""
        real = console_api.Console.get
        for failing in ("/members", "/api/guilds"):
            rig = Rig(self)
            self.same_name_guilds(1, 1)

            def get(console, path, params=None, failing=failing):
                if path == failing or (failing == "/members" and path.endswith("/members")):
                    raise console_api.ConsoleError("could not reach the console (test)")
                return real(console, path, params)

            with mock.patch.object(console_api.Console, "get", get):
                reader = console_api.Console(rig.fake.url, KEY, allow_http=True, sleep=lambda s: None)
                notes = []
                tabs = console_api.portal_player(reader, "Aaa", notes.append, actor_id="101")
            self.assertIsNotNone(tabs, failing)
            self.assertEqual([v["name"] for v in tabs["player"]["vehicles"]], ["VehAaa"], failing)
            self.assertEqual(tabs["player"]["guild"], {"name": self.GUILD_NAME}, failing)

    def test_the_hosted_dataset_takes_its_guild_count_from_the_guild_that_holds_the_viewer(self):
        """End to end through the collector: a search that is dominated by another guild of the same name changes nothing of the viewer's."""
        rig = Rig(self)
        self.guilds([{"guild_id": "90", "guild_name": self.GUILD_NAME, "member_count": 777},
                     {"guild_id": "91", "guild_name": self.GUILD_NAME, "member_count": 2}],
                    {"90": [{"character_name": "Stranger One", "player_id": "900", "role_id": 1}],
                     "91": [{"character_name": "Aaa", "player_id": "101", "role_id": 1}]})
        rig.ask(SID_A)
        self.assertEqual(rig.run()["built"], 1, rig.logbuf.getvalue())
        (row,) = rig.rows()
        data = json.loads(self.read(rig, row))
        self.assertEqual(data["player"]["guild"], {"name": self.GUILD_NAME, "membershipCount": 2})
        self.assertNotIn("Stranger One", self.read(rig, row))

    def test_the_hosted_dataset_drops_the_count_of_a_guild_that_was_not_shown_to_be_the_viewers(self):
        rig = Rig(self)
        self.guilds([{"guild_id": "90", "guild_name": self.GUILD_NAME, "member_count": 777}],
                    {"90": [{"character_name": "Stranger One", "player_id": "900", "role_id": 1}]})
        rig.ask(SID_A)
        self.assertEqual(rig.run()["built"], 1, rig.logbuf.getvalue())
        (row,) = rig.rows()
        text = self.read(rig, row)
        self.assertEqual(json.loads(text)["player"]["guild"], {"name": self.GUILD_NAME})
        self.assertNotIn("777", text)
        self.assertNotIn("Stranger One", text)

    def test_a_name_search_that_fails_does_not_drop_the_tabs_of_a_pinned_read(self):
        rig = Rig(self)
        reader = console_api.Console(rig.fake.url, KEY, allow_http=True, sleep=lambda s: None)
        for answer in ((503, {}), (404, {}), (403, {}), (200, {"rows": "odd"})):
            rig.fake.override["/api/players/search?q=Aaa"] = answer
            notes = []
            tabs = console_api.portal_player(reader, "Aaa", notes.append, actor_id="101")
            self.assertIsNotNone(tabs, (answer, notes))
            self.assertEqual([v["name"] for v in tabs["player"]["vehicles"]], ["VehAaa"], answer)
            self.assertNotIn("playtimeSeconds", tabs)  # the row held nothing
            status = console_api.player_status(reader, "Aaa", notes.append, actor_id="101")
            self.assertEqual(status["level"], 189, answer)
            self.assertIsNone(console_api.portal_player(reader, "Aaa", notes.append))  # an unpinned read still needs the search

    def test_a_profile_that_names_no_actor_is_not_used_by_a_pinned_read(self):
        rig = Rig(self)
        del rig.fake.actor_tabs["101"][""]["player"]["actor_id"]
        rig.fake.platforms = {}  # the fake would write the right id into the profile
        reader = console_api.Console(rig.fake.url, KEY, allow_http=True, sleep=lambda s: None)
        notes = []
        self.assertIsNone(console_api.portal_player(reader, "Aaa", notes.append, actor_id="101"))
        self.assertTrue(any("names none" in n for n in notes), notes)
        rig.fake.actor_tabs["101"][""]["player"]["actor_id"] = "0101"  # the same number written another way is the same actor
        self.assertIsNotNone(console_api.portal_player(reader, "Aaa", actor_id="101"))

    def test_a_viewer_whose_steam_id_matches_no_profile_gets_no_dataset_though_their_name_exists(self):
        rig = Rig(self)
        self.add_namesake(rig, steam=self.SID_OTHER)  # a character named Aaa exists, with another Steam id
        rig.fake.players.append(("104", "Ccc"))
        rig.fake.platforms["104"] = {"platform_id": None, "platform_name": "Steam"}  # a profile that names no Steam id
        rig.ask(SID_C)
        counts = rig.run()
        self.assertEqual((counts["built"], counts["dropped"]), (0, 1), rig.logbuf.getvalue())
        self.assertEqual(rig.rows(), [])
        self.assertEqual(os.listdir(rig.datasets), [])
        self.assertEqual([p for p in self.actor_paths(rig) if p.count("/") > 3], [])  # no tab or status read for anyone

    def read(self, rig, row):
        with open(os.path.join(rig.datasets, row["dataset"]), encoding="utf-8") as f:
            return f.read()


class ConsoleBlips(unittest.TestCase):
    """PRF-1 and PRF-2: a failure on the console's side is not the player's data being unusable, and a refresh never trades a complete
    dataset for a degraded one."""

    def text(self, rig):
        (row,) = rig.rows()
        with open(os.path.join(rig.datasets, row["dataset"]), encoding="utf-8") as f:
            return f.read()

    def test_a_503_in_the_middle_of_a_first_build_keeps_the_request_and_sets_no_wait(self):
        rig = Rig(self)
        rig.fake.override["/api/bases/5/inventory"] = (503, {})
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual((counts["built"], counts["dropped"]), (0, 0), rig.logbuf.getvalue())
        self.assertEqual(rig.rows(), [])
        self.assertEqual(len(rig.collector.queue), 1)  # the ask waits
        self.assertEqual(rig.collector.negative, {})  # no hour of silence
        self.assertIn("event=run-stopped err=ConsoleFailed", rig.logbuf.getvalue())
        self.assertNotIn("event=unbuildable", rig.logbuf.getvalue())
        del rig.fake.override["/api/bases/5/inventory"]
        self.assertEqual(rig.run()["built"], 1)
        self.assertIn("BaseAaa", self.text(rig))

    def test_a_503_on_an_optional_tab_during_a_first_build_does_not_make_a_degraded_dataset(self):
        rig = Rig(self)
        rig.fake.override["/api/players/101/vitals"] = (503, {})
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual((counts["built"], counts["dropped"]), (0, 0), rig.logbuf.getvalue())
        self.assertEqual(rig.rows(), [])
        self.assertEqual(len(rig.collector.queue), 1)
        self.assertEqual(rig.collector.negative, {})
        self.assertIn("event=run-stopped err=Degraded", rig.logbuf.getvalue())
        del rig.fake.override["/api/players/101/vitals"]
        self.assertEqual(rig.run()["built"], 1)

    def test_a_429_that_never_ends_on_an_optional_read_is_the_consoles_failure_too(self):
        rig = Rig(self)
        rig.fake.override["/api/players/101/vitals"] = (429, {}, [("retry-after", "1")])
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual((counts["built"], counts["dropped"]), (0, 0), rig.logbuf.getvalue())
        self.assertEqual(rig.collector.negative, {})
        self.assertIn("event=run-stopped err=Degraded", rig.logbuf.getvalue())

    def test_a_404_on_an_optional_tab_is_not_a_console_failure(self):
        """A route the console does not have is the console's answer, not a blip: the dataset is built without that tab."""
        rig = Rig(self)
        rig.fake.override["/api/players/101/vitals"] = (404, {})
        rig.ask(SID_A)
        self.assertEqual(rig.run()["built"], 1, rig.logbuf.getvalue())

    def test_the_hour_of_silence_is_for_the_players_own_data_and_the_consoles_odd_answer_waits_less(self):
        console = hosted_collector.console_api
        for effect, wait in ((KeyError("Aaa"), hosted_collector.NEGATIVE["unbuildable"]),
                             (console.ConsoleError("odd answer"), hosted_collector.NEGATIVE["retry"])):
            with self.subTest(type(effect).__name__):
                rig = Rig(self)
                rig.ask(SID_A)
                with mock.patch.object(console, "fetch", side_effect=effect):
                    counts = rig.run()
                self.assertEqual(counts["dropped"], 1, rig.logbuf.getvalue())
                self.assertEqual(list(rig.collector.negative.values()), [rig.now + wait])
        self.assertLess(hosted_collector.NEGATIVE["retry"], hosted_collector.NEGATIVE["unbuildable"])

    def refreshed_rig(self):
        rig = Rig(self, refresh_hours=24)
        rig.ask(SID_A)
        rig.run()
        (row,) = rig.rows()
        path = os.path.join(rig.datasets, row["dataset"])
        with open(path, encoding="utf-8") as f:
            complete = f.read()
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        return rig, path, complete

    def test_a_search_that_fails_during_a_refresh_keeps_the_complete_file(self):
        rig, path, complete = self.refreshed_rig()
        self.assertIn("VehAaa", complete)
        rig.fake.override["/api/players/search?q=Aaa"] = (503, {})  # the name search of the build; the listing's own searches are others
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual(counts["refreshed"], 0)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), complete)  # not one byte of it replaced
        lines = [t for t in rig.logbuf.getvalue().splitlines() if "event=refresh-skipped" in t]
        self.assertEqual(len(lines), 1, rig.logbuf.getvalue())
        self.assertTrue(lines[0].endswith("why=Degraded"), lines[0])
        self.assertRegex(lines[0], hosted_collector.Log.LINE.pattern)
        # the next ask, with the console well again, refreshes
        del rig.fake.override["/api/players/search?q=Aaa"]
        rig.ask(SID_A)
        self.assertEqual(rig.run()["refreshed"], 1, rig.logbuf.getvalue())

    def test_a_tab_that_fails_with_a_503_during_a_refresh_keeps_the_complete_file(self):
        rig, path, complete = self.refreshed_rig()
        rig.fake.override["/api/players/101/progression"] = (503, {})
        rig.ask(SID_A)
        self.assertEqual(rig.run()["refreshed"], 0)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), complete)
        self.assertIn("event=refresh-skipped why=Degraded", rig.logbuf.getvalue())
        del rig.fake.override["/api/players/101/progression"]
        rig.ask(SID_A)
        self.assertEqual(rig.run()["refreshed"], 1)

    SERVER_WIDE = ("/api/admin/landsraad", "/api/exchange/stats", "/api/server/status", "/api/guilds")

    def break_server_wide(self, rig):
        for path in self.SERVER_WIDE + ("/api/players/deleted-characters", "/api/exchange/items", "/api/exchange/market",
                                        "/api/admin/landsraad/terms", "/api/admin/landsraad/decrees"):
            rig.fake.override[path] = (503, {})

    def test_a_5xx_on_routes_that_are_the_same_for_every_player_does_not_fail_a_first_build(self):
        """F2: server status, the market, the Landsraad and guild lists failing leave a part out; they are no reason to refuse a build."""
        rig = Rig(self)
        self.break_server_wide(rig)
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual(counts["built"], 1, rig.logbuf.getvalue())
        asked = {p.split("?")[0] for _, p in rig.fake.requests}
        for path in self.SERVER_WIDE:
            self.assertIn(path, asked)  # the build did read it, and it failed
        self.assertNotIn("run-stopped", rig.logbuf.getvalue())
        self.assertIn("VehAaa", self.text(rig))

    def test_a_5xx_on_routes_that_are_the_same_for_every_player_does_not_stop_a_refresh(self):
        rig, path, complete = self.refreshed_rig()
        self.break_server_wide(rig)
        # The failures are not the player's (no Degraded, nothing stopped), but the new file shows less than the old one (issue 328): it is kept
        # out for two passes, which go on to the end, and taken on the third.
        for _ in range(hosted_collector.MAX_BLIPS - 1):
            rig.ask(SID_A)
            self.assertEqual(rig.run()["refreshed"], 0, rig.logbuf.getvalue())
            rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        self.assertEqual(self.text(rig), complete)
        rig.ask(SID_A)
        self.assertEqual(rig.run()["refreshed"], 1, rig.logbuf.getvalue())
        self.assertEqual([t.split("why=")[1] for t in rig.logbuf.getvalue().splitlines() if "refresh-skipped" in t],
                         ["Poorer"] * (hosted_collector.MAX_BLIPS - 1))
        self.assertNotIn("run-stopped", rig.logbuf.getvalue())
        self.assertIn("VehAaa", self.text(rig))

    def test_the_two_kinds_of_route_are_told_apart(self):
        for path in ("/api/server/status", "/api/guilds", "/api/guilds/5/members", "/api/exchange/stats", "/api/exchange/items",
                     "/api/admin/landsraad", "/api/sietches/dimensions", "/api/players/deleted-characters"):
            self.assertTrue(hosted_collector.server_wide(path), path)
        for path in ("/api/players/search", "/api/players/101", "/api/players/101/vitals", "/api/bases", "/api/bases/5/inventory",
                     "/api/vehicles/5/storage"):
            self.assertFalse(hosted_collector.server_wide(path), path)

    def test_a_player_whose_reads_always_fail_does_not_hold_the_queue_for_ever(self):
        """F1: the pass ends on the first two failures; the third sets that ask aside (15 minutes) and the next player is built."""
        rig = Rig(self)
        rig.fake.override["/api/players/101/specs"] = (503, {})  # a required read: an optional one is published without, see below
        rig.ask(SID_A, SID_B)
        for _ in range(2):
            counts = rig.run()
            self.assertEqual((counts["built"], counts["dropped"]), (0, 0), rig.logbuf.getvalue())
            self.assertEqual(len(rig.collector.queue), 2)
        counts = rig.run()
        self.assertEqual((counts["built"], counts["dropped"]), (1, 1), rig.logbuf.getvalue())
        self.assertIn("event=dropped why=retry", rig.logbuf.getvalue())
        self.assertEqual([r["steam_id"] for r in rig.rows()], [SID_B])
        self.assertEqual(rig.collector.queue, [])
        self.assertEqual(rig.collector.negative[rig.collector.hash_of(SID_A)], rig.now + hosted_collector.NEGATIVE["retry"])
        self.assertEqual(rig.collector.blips, {})

    def test_a_blip_that_passes_is_forgotten(self):
        rig = Rig(self)
        rig.fake.override["/api/players/101/vitals"] = (503, {})
        rig.ask(SID_A)
        rig.run()
        rig.run()
        del rig.fake.override["/api/players/101/vitals"]
        self.assertEqual(rig.run()["built"], 1)
        self.assertEqual(rig.collector.blips, {})

    def test_a_dataset_whose_refresh_always_fails_is_set_aside_and_the_pass_goes_on(self):
        rig = Rig(self, refresh_hours=1)
        rig.ask(SID_A, SID_B)
        self.assertEqual(rig.run()["built"], 2)
        token = {r["steam_id"]: r["dataset"] for r in rig.rows()}
        path_b = os.path.join(rig.datasets, token[SID_B])
        rig.collector.built[token[SID_A]]["at"] -= 10  # A is due first
        with open(path_b, "w", encoding="utf-8") as f:
            f.write("{}")
        rig.fake.override["/api/players/101/vitals"] = (503, {})
        rig.now += 3700
        for _ in range(2):
            rig.run()
            self.assertEqual(open(path_b, encoding="utf-8").read(), "{}")  # the pass ended at A: B waits behind it
        counts = rig.run()
        self.assertEqual(counts["refreshed"], 1, rig.logbuf.getvalue())
        self.assertNotEqual(open(path_b, encoding="utf-8").read(), "{}")  # B was refreshed in the same pass
        self.assertEqual(rig.collector.built[token[SID_A]]["at"], int(rig.now))  # A waits another interval
        lines = [t for t in rig.logbuf.getvalue().splitlines() if "event=refresh-skipped" in t]
        self.assertEqual([t.split("why=")[1] for t in lines], ["Degraded", "Degraded", "SetAside"], rig.logbuf.getvalue())

    def test_a_refresh_that_meets_a_failing_specs_read_logs_the_skip_too(self):
        """F7: ConsoleFailed is logged like the other reasons, and the old file stays."""
        rig, path, complete = self.refreshed_rig()
        rig.fake.override["/api/players/101/specs"] = (503, {})
        rig.ask(SID_A)
        self.assertEqual(rig.run()["refreshed"], 0)
        lines = [t for t in rig.logbuf.getvalue().splitlines() if "event=refresh-skipped" in t]
        self.assertEqual(len(lines), 1, rig.logbuf.getvalue())
        self.assertTrue(lines[0].endswith("why=ConsoleFailed"), lines[0])
        self.assertRegex(lines[0], hosted_collector.Log.LINE.pattern)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), complete)

    def test_a_budget_that_ran_out_after_failed_reads_is_the_consoles_not_the_datasets(self):
        """F6: a failure came first, so the dataset is not called too large."""
        console = hosted_collector.console_api

        def fetch(reader, *args, **kwargs):
            reader.fail("/api/players/101/vitals")
            raise hosted_collector.Budget()

        rig = Rig(self)
        rig.ask(SID_A)
        with mock.patch.object(console, "fetch", fetch):
            rig.run()
        self.assertIn("event=run-stopped err=ConsoleFailed", rig.logbuf.getvalue())
        self.assertEqual(rig.collector.negative, {})

    def test_a_failed_name_search_stops_the_build_before_the_reads_that_would_follow(self):
        """F5: no base, storage or tab read is spent once the guard search has failed."""
        rig = Rig(self)
        rig.fake.override["/api/players/search?q=Aaa"] = (503, {})
        rig.ask(SID_A)
        rig.run()
        self.assertIn("event=run-stopped err=Degraded", rig.logbuf.getvalue())
        paths = [p for _, p in rig.fake.requests]
        self.assertFalse([p for p in paths if p.startswith("/api/bases")], paths)
        self.assertFalse([p for p in paths if p.count("/") > 3 and p.startswith("/api/players/10")], paths)

    def test_no_base_is_logged_only_for_a_dataset_that_is_kept(self):
        """F8: a build that ends as Degraded says nothing about bases."""
        rig = Rig(self)
        rig.fake.bases = [b for b in rig.fake.bases if b["owner_name"] != "Aaa"]
        rig.fake.override["/api/players/101/vitals"] = (503, {})
        rig.ask(SID_A)
        rig.run()
        self.assertNotIn("built-without-bases", rig.logbuf.getvalue())
        del rig.fake.override["/api/players/101/vitals"]
        rig.run()
        self.assertIn("built-without-bases", rig.logbuf.getvalue())

    def test_a_failure_before_a_build_is_not_the_builds(self):
        """F9: the count the build starts from is the one it compares with."""
        rig = Rig(self)
        collector = rig.start()
        reader = collector.make_reader()
        collector.refresh_listing(reader)
        collector.read_profiles(reader)
        reader.fail("/api/players/101/vitals")  # an earlier build of the pass failed
        self.assertIn(b"BaseAaa", collector.build_dataset(reader, "101"))
        reader.fail("/api/players/101/vitals")  # and another
        self.assertIn(b"BaseAaa", collector.build_dataset(reader, "101"))
        self.assertEqual(reader.failures, 2)

    def test_one_degraded_build_among_several_characters_of_one_steam_id_publishes_none(self):
        rig = Rig(self)
        rig.fake.players.append(("103", "Aaa Alt"))
        rig.fake.platforms["103"] = {"platform_id": SID_A, "platform_name": "Steam"}
        rig.fake.override["/api/players/103/vitals"] = (503, {})
        rig.ask(SID_A)
        rig.run()
        self.assertEqual(rig.rows(), [])
        self.assertEqual(os.listdir(rig.datasets), [])  # not one file of a half-built set
        self.assertEqual(len(rig.collector.queue), 1)
        del rig.fake.override["/api/players/103/vitals"]
        self.assertEqual(rig.run()["built"], 1)
        self.assertEqual(len(rig.rows()), 2)

    def test_a_profile_that_fails_with_a_5xx_does_not_replace_the_known_steam_id(self):
        """F3: the cached hash stays, so the refresh does not find the dataset no longer theirs and forget it for good."""
        rig, path, complete = self.refreshed_rig()
        known = rig.collector.profiles["101"][0]
        rig.now += hosted_collector.PROFILE_TTL + 1
        rig.fake.override["/api/players/101"] = (503, {})
        rig.ask(SID_A)
        self.assertEqual(rig.run()["refreshed"], 0)
        self.assertEqual(rig.collector.profiles["101"][0], known)
        self.assertNotIn("why=Forgotten", rig.logbuf.getvalue())
        self.assertEqual(len(rig.collector.built), 1)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), complete)
        del rig.fake.override["/api/players/101"]
        rig.ask(SID_A)
        self.assertEqual(rig.run()["refreshed"], 1, rig.logbuf.getvalue())

    def test_a_profile_never_read_is_tried_again_and_only_then_recorded_as_unread(self):
        rig = Rig(self)
        rig.fake.override["/api/players/101"] = (503, {})
        rig.ask(SID_A)
        for _ in range(hosted_collector.MAX_BLIPS - 1):
            rig.run()
            self.assertNotIn("101", rig.collector.profiles)
            self.assertEqual(len(rig.collector.queue), 1)
        rig.run()
        self.assertIs(rig.collector.profiles["101"][0], hosted_collector.UNKNOWN)  # not "no Steam id": nothing is known (issue 276)

    # ---- issue 276: follow-ups to the console-failure handling ----

    def test_a_restart_with_an_unread_profile_keeps_the_dataset_and_refreshes_it_when_the_profile_answers(self):
        """Item 1: after a restart the profiles are gone; a profile that fails on every try is unknown, not "someone else's"."""
        rig, path, complete = self.refreshed_rig()
        (token,) = rig.collector.built
        rig.collector.profiles.clear()  # profiles are held in memory only
        rig.collector.listing, rig.collector.listing_at = {}, 0.0
        rig.fake.override["/api/players/101"] = (503, {})
        for _ in range(hosted_collector.MAX_BLIPS):
            rig.ask(SID_A)
            rig.run()
            rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        self.assertNotIn("why=Forgotten", rig.logbuf.getvalue())
        self.assertIn(token, rig.collector.built)
        self.assertNotIn(token, rig.collector.dropped)
        self.assertIs(rig.collector.profiles["101"][0], hosted_collector.UNKNOWN)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), complete)  # the file is kept
        self.assertIn("why=ConsoleFailed", rig.logbuf.getvalue())  # and the skip is logged
        del rig.fake.override["/api/players/101"]
        rig.now += hosted_collector.PROFILE_FAIL_TTL + 1
        rig.ask(SID_A)
        self.assertEqual(rig.run()["refreshed"], 1, rig.logbuf.getvalue())

    def test_a_profile_that_answers_with_another_steam_id_still_forgets_the_dataset(self):
        """Item 1 keeps the other half: a different id hash is a real answer, and the dataset is forgotten."""
        rig, path, complete = self.refreshed_rig()
        rig.collector.profiles.clear()
        rig.collector.listing, rig.collector.listing_at = {}, 0.0
        rig.fake.platforms["101"] = {"platform_id": SID_C, "platform_name": "Steam"}
        rig.ask(SID_A)
        rig.run()
        self.assertIn("why=Forgotten", rig.logbuf.getvalue())

    def test_a_refresh_of_a_dataset_published_without_an_optional_part_takes_the_same_failure_on_its_third_try(self):
        """Items 2 and 4: the stored file already lacks the status, so a fresh file that lacks it too is no poorer and replaces it."""
        rig = Rig(self, refresh_hours=24)
        rig.fake.override["/api/players/101/vitals"] = (503, {})
        rig.ask(SID_A)
        for _ in range(hosted_collector.MAX_BLIPS):
            rig.run()
        old = self.text(rig)
        (row,) = rig.rows()
        path = os.path.join(rig.datasets, row["dataset"])
        self.assertEqual(rig.logbuf.getvalue().count("event=built-degraded"), 1)
        self.assertNotIn("BaseNew", old)
        rig.fake.actor_tabs["101"]["bases"]["rows"][0]["name"] = "BaseNew"
        refreshed = []
        for _ in range(hosted_collector.MAX_BLIPS):
            rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
            rig.ask(SID_A)
            refreshed.append(rig.run()["refreshed"])
        self.assertEqual(refreshed, [0, 0, 1], rig.logbuf.getvalue())
        with open(path, encoding="utf-8") as f:
            self.assertIn("BaseNew", f.read())
        lines = [t.split("why=")[1] for t in rig.logbuf.getvalue().splitlines() if "event=refresh-skipped" in t]
        self.assertEqual(lines, ["Degraded", "Degraded"])
        self.assertEqual(rig.logbuf.getvalue().count("event=built-degraded"), 2)  # said once the new file was written
        self.assertNotIn(("t", next(iter(rig.collector.built))), rig.collector.blips)

    def test_a_refresh_never_takes_the_degraded_file_when_the_old_one_shows_more(self):
        """Item 2 stays safe: the third try accepts only a file that is no poorer; a complete one is kept (SetAside)."""
        rig, path, complete = self.refreshed_rig()
        rig.fake.override["/api/players/101/vitals"] = (503, {})
        for _ in range(hosted_collector.MAX_BLIPS):
            rig.ask(SID_A)
            rig.run()
            rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), complete)
        self.assertNotIn("built-degraded", rig.logbuf.getvalue())
        self.assertIn("why=SetAside", rig.logbuf.getvalue())

    def test_no_poorer_compares_what_a_dataset_shows(self):
        rig = Rig(self)
        collector = rig.start()
        path = os.path.join(rig.work, "old.json")

        def write(player):
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"player": player}, f)

        write({"overview": {"characterName": "A"}, "vehicles": []})
        same = json.dumps({"player": {"overview": {"characterName": "A"}, "vehicles": [], "skills": []}})
        self.assertTrue(collector.no_poorer(same, path))
        write({"overview": {"characterName": "A"}, "console": {"level": 3}})
        self.assertFalse(collector.no_poorer(same, path))  # the old file shows the status, the new one does not
        write({"overview": {"characterName": "A", "guild": "G"}})
        self.assertFalse(collector.no_poorer(same, path))  # nor the guild in the overview
        # a list section whose rows lose a key inside (a vehicle's cargo, a base's water) is poorer though the section is still there
        write({"vehicles": [{"name": "A", "cargo": {}}, {"name": "B", "cargo": {}}], "bases": [{"name": "X", "waterStored": 1}]})
        fewer_cargo = json.dumps({"player": {"vehicles": [{"name": "A", "cargo": {}}, {"name": "B"}], "bases": [{"name": "X", "waterStored": 1}]}})
        no_water = json.dumps({"player": {"vehicles": [{"name": "A", "cargo": {}}, {"name": "B", "cargo": {}}], "bases": [{"name": "X"}]}})
        everything = json.dumps({"player": {"vehicles": [{"name": "A", "cargo": {}}, {"name": "B", "cargo": {}}, {"name": "C"}],
                                            "bases": [{"name": "X", "waterStored": 1}]}})
        self.assertFalse(collector.no_poorer(fewer_cargo, path))
        self.assertFalse(collector.no_poorer(no_water, path))
        self.assertTrue(collector.no_poorer(everything, path))  # one more vehicle is not poorer
        with open(path, "w", encoding="utf-8") as f:
            f.write("{not json")
        self.assertFalse(collector.no_poorer(same, path))
        self.assertFalse(collector.no_poorer(same, os.path.join(rig.work, "missing.json")))

    def complete_rig(self):
        """A rig whose first dataset is complete, with a vehicle cargo hold and a base's water tanks in it."""
        rig = Rig(self, refresh_hours=24)
        rig.fake.actor_tabs["101"]["vehicles"]["rows"][0]["id"] = "4001"
        rig.fake.vehicle_storage["4001"] = {"supported": True, "found": True, "maxSlots": 30, "usedSlots": 1, "maxVolume": 100,
                                            "currentVolume": 7, "volumeComplete": True,
                                            "slots": [{"templateId": "OilAaa", "quantity": 3, "qualityLevel": 0, "positionIndex": 0}]}
        rig.fake.water["5"] = {"supported": True, "baseId": 5, "containers": [
            {"type": "waterCistern", "count": 2, "stored": 100, "capacity": 200, "percent": 50}]}
        rig.ask(SID_A)
        self.assertEqual(rig.run()["built"], 1, rig.logbuf.getvalue())
        (row,) = rig.rows()
        path = os.path.join(rig.datasets, row["dataset"])
        with open(path, "rb") as f:
            complete = f.read()
        self.assertIn(b'"cargo"', complete)
        self.assertIn(b'"waterStored"', complete)
        return rig, path, complete

    def test_a_cargo_or_water_read_that_keeps_failing_never_replaces_a_complete_file(self):
        """Review of PR 296, M1: the failure is inside a section that stays, so only counting rows per key sees the loss."""
        for route, word in (("/api/vehicles/4001/storage", b'"cargo"'), ("/api/bases/5/water", b'"waterStored"')):
            with self.subTest(route):
                rig, path, complete = self.complete_rig()
                rig.fake.override[route] = (503, {})
                for _ in range(hosted_collector.MAX_BLIPS):
                    rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
                    rig.ask(SID_A)
                    rig.run()
                with open(path, "rb") as f:
                    self.assertEqual(f.read(), complete)  # byte for byte
                self.assertNotIn("built-degraded", rig.logbuf.getvalue())
                lines = [t.split("why=")[1] for t in rig.logbuf.getvalue().splitlines() if "event=refresh-skipped" in t]
                self.assertEqual(lines, ["Degraded", "Degraded", "SetAside"])

    def test_a_tombstone_that_appears_during_a_degraded_first_build_leaves_no_file_and_no_built_line(self):
        """Review of PR 296, L2: the real final check of a first build is the one inside publish."""
        rig = Rig(self)
        rig.fake.override["/api/players/101/vitals"] = (503, {})
        rig.ask(SID_A)
        for _ in range(hosted_collector.MAX_BLIPS - 1):
            rig.run()
        # the check at the start of the request says no tombstone; the one inside publish, after the build, says there is one
        with mock.patch.object(hosted_collector.Collector, "tombstoned", side_effect=[False, True]):
            rig.run()
        self.assertEqual(rig.rows(), [])
        self.assertEqual(os.listdir(rig.datasets), [])
        self.assertNotIn("built-degraded", rig.logbuf.getvalue())

    def test_a_file_that_stops_being_supported_during_a_degraded_third_try_is_not_written_or_announced(self):
        """Review of PR 296, L2: the second state and link check of a refresh."""
        rig = Rig(self, refresh_hours=24)
        rig.fake.override["/api/players/101/vitals"] = (503, {})
        rig.ask(SID_A)
        for _ in range(hosted_collector.MAX_BLIPS):
            rig.run()
        (row,) = rig.rows()
        path = os.path.join(rig.datasets, row["dataset"])
        with open(path, "rb") as f:
            before = f.read()
        self.assertEqual(rig.logbuf.getvalue().count("built-degraded"), 1)
        rig.fake.actor_tabs["101"]["bases"]["rows"][0]["name"] = "BaseNew"
        for _ in range(hosted_collector.MAX_BLIPS - 1):
            rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
            rig.ask(SID_A)
            rig.run()
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        rig.ask(SID_A)
        with mock.patch.object(hosted_collector.Collector, "sound_row", side_effect=[True, False]):  # before the build, after it
            rig.run()
        with open(path, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(rig.logbuf.getvalue().count("built-degraded"), 1)  # only the first build's
        self.assertIn("why=Forgotten", rig.logbuf.getvalue())

    def test_an_unknown_profile_is_skipped_by_the_scheduled_refresh_too(self):
        rig = Rig(self, refresh_hours=1)
        rig.ask(SID_A)
        rig.run()
        (token,) = rig.collector.built
        rig.collector.profiles.clear()
        rig.collector.listing, rig.collector.listing_at = {}, 0.0
        rig.fake.override["/api/players/101"] = (503, {})
        for _ in range(hosted_collector.MAX_BLIPS):
            rig.now += 3700
            rig.run()
        self.assertIs(rig.collector.profiles["101"][0], hosted_collector.UNKNOWN)
        self.assertIn(token, rig.collector.built)
        self.assertNotIn("why=Forgotten", rig.logbuf.getvalue())

    def test_a_key_refused_on_the_accepting_try_is_fatal_and_publishes_nothing(self):
        """Item 3, first build."""
        rig = Rig(self)
        rig.fake.override["/api/players/101/vitals"] = (503, {})
        rig.ask(SID_A)
        for _ in range(hosted_collector.MAX_BLIPS - 1):
            rig.run()
        rig.fake.override["/api/players/101/vitals"] = (401, {"error": "no"})
        with self.assertRaises(hosted_collector.Fatal):
            rig.run()
        self.assertEqual(rig.rows(), [])
        self.assertNotIn("built-degraded", rig.logbuf.getvalue())

    def test_a_key_refused_on_the_accepting_try_of_a_refresh_is_fatal_and_keeps_the_file(self):
        """Item 3, refresh."""
        rig = Rig(self, refresh_hours=24)
        rig.fake.override["/api/players/101/vitals"] = (503, {})
        rig.ask(SID_A)
        for _ in range(hosted_collector.MAX_BLIPS):
            rig.run()
        (row,) = rig.rows()
        path = os.path.join(rig.datasets, row["dataset"])
        with open(path, encoding="utf-8") as f:
            before = f.read()
        rig.fake.actor_tabs["101"]["bases"]["rows"][0]["name"] = "BaseNew"
        for _ in range(hosted_collector.MAX_BLIPS - 1):
            rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
            rig.ask(SID_A)
            rig.run()
        rig.fake.override["/api/players/101/vitals"] = (401, {"error": "no"})
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        rig.ask(SID_A)
        with self.assertRaises(hosted_collector.Fatal):
            rig.run()
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), before)

    def test_the_degraded_built_line_comes_after_the_final_checks(self):
        """Item 4: a dataset that then fails the size check is not announced as built."""
        rig = Rig(self)
        rig.fake.override["/api/players/101/vitals"] = (503, {})
        rig.ask(SID_A)
        for _ in range(hosted_collector.MAX_BLIPS - 1):
            rig.run()
        with mock.patch.object(hosted_collector, "MAX_DATASET", 10):
            rig.run()
        self.assertEqual(rig.rows(), [])
        self.assertIn("event=unbuildable err=Unusable", rig.logbuf.getvalue())
        self.assertNotIn("built-degraded", rig.logbuf.getvalue())

    def test_an_unread_profile_is_read_once_per_pass_however_many_asks_wait(self):
        """Item 5: two asks, one failing profile: one failing read in the pass, and the counter still counts one pass."""
        rig = Rig(self)
        rig.fake.players.append(("105", "Eee"))
        rig.fake.platforms["105"] = {"platform_id": SID_C, "platform_name": "Steam"}
        rig.fake.override["/api/players/105"] = (503, {})
        rig.ask(SID_A, SID_B)
        for passes in (1, 2):
            rig.run()
            self.assertEqual([p for _, p in rig.fake.requests].count("/api/players/105"), passes)
            self.assertEqual(rig.collector.blips[("p", "105")][0], passes)

    def test_the_counter_of_a_request_that_ended_in_an_unexpected_error_is_dropped(self):
        """Item 6, first counter."""
        rig = Rig(self)
        rig.fake.override["/api/players/101/vitals"] = (503, {})
        rig.ask(SID_A)
        rig.run()
        self.assertEqual(len(rig.collector.blips), 1)
        with mock.patch.object(hosted_collector.Collector, "build_dataset", side_effect=RuntimeError("odd")):
            rig.run()
        self.assertIn("event=unbuildable err=Unexpected", rig.logbuf.getvalue())
        self.assertEqual(rig.collector.queue, [])
        self.assertEqual(rig.collector.blips, {})

    def test_the_profile_counter_of_an_actor_that_left_the_listing_is_dropped(self):
        """Item 6, second counter."""
        rig = Rig(self)
        rig.fake.players.append(("105", "Eee"))
        rig.fake.platforms["105"] = {"platform_id": SID_C, "platform_name": "Steam"}
        rig.fake.override["/api/players/105"] = (503, {})
        rig.ask(SID_A)
        rig.run()
        self.assertIn(("p", "105"), rig.collector.blips)
        rig.fake.players = [p for p in rig.fake.players if p[0] != "105"]
        rig.now += hosted_collector.LIST_TTL + 1
        rig.ask(SID_A)
        rig.run()
        self.assertNotIn(("p", "105"), rig.collector.blips)
        self.assertNotIn("105", rig.collector.profile_failed)

    def test_a_refresh_does_not_wait_for_an_unrelated_profile_the_console_cannot_answer(self):
        """Review 2, finding 1: a new character whose profile answers 503 holds back nobody's refresh and logs no ReadsRanOut."""
        rig = Rig(self, refresh_hours=24)
        rig.ask(SID_A, SID_B)
        self.assertEqual(rig.run()["built"], 2)
        paths = {r["steam_id"]: os.path.join(rig.datasets, r["dataset"]) for r in rig.rows()}
        for path in paths.values():
            with open(path, "w", encoding="utf-8") as f:
                f.write("{}")
        rig.fake.players.append(("105", "Eee"))
        rig.fake.platforms["105"] = {"platform_id": SID_C, "platform_name": "Steam"}
        rig.fake.override["/api/players/105"] = (503, {})
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        rig.ask(SID_A, SID_B)
        self.assertEqual(rig.run()["refreshed"], 2, rig.logbuf.getvalue())
        for path in paths.values():
            self.assertNotEqual(open(path, encoding="utf-8").read(), "{}")
        self.assertNotIn("refresh-skipped", rig.logbuf.getvalue())
        self.assertNotIn("105", rig.collector.profiles)  # not known yet, and not recorded as "no Steam id"

    def test_a_first_build_waits_while_a_profile_is_unknown_and_counts_passes_not_calls(self):
        rig = Rig(self)
        rig.fake.players.append(("105", "Eee"))
        rig.fake.platforms["105"] = {"platform_id": SID_C, "platform_name": "Steam"}
        rig.fake.override["/api/players/105"] = (503, {})
        rig.ask(SID_A, SID_B)
        for _ in range(2):
            counts = rig.run()
            self.assertEqual((counts["built"], counts["dropped"]), (0, 0))
            self.assertEqual(len(rig.collector.queue), 2)
        self.assertEqual(rig.collector.blips[("p", "105")][0], 2)  # two passes, though each pass read the profile for two asks
        self.assertEqual(rig.run()["built"], 2, rig.logbuf.getvalue())

    def test_a_dataset_that_fails_on_an_optional_read_is_set_aside_with_its_own_word_through_the_open_ask(self):
        for route, word in (("vitals", "SetAside"), ("specs", "ConsoleFailed")):
            with self.subTest(route):
                rig, path, complete = self.refreshed_rig()
                (token,) = rig.collector.built
                rig.fake.override["/api/players/101/" + route] = (503, {})
                for _ in range(3):
                    rig.ask(SID_A)
                    rig.run()
                with open(path, encoding="utf-8") as f:
                    self.assertEqual(f.read(), complete)  # the old file is never replaced by a degraded one
                self.assertEqual(rig.collector.built[token]["at"], int(rig.now))  # waits another interval; the pass was not ended
                lines = [t.split("why=")[1] for t in rig.logbuf.getvalue().splitlines() if "event=refresh-skipped" in t]
                self.assertEqual(lines, ["Degraded" if route == "vitals" else "ConsoleFailed"] * 2 + [word])
                self.assertEqual(rig.logbuf.getvalue().count("run-stopped"), 2)
                self.assertNotIn(("t", token), rig.collector.blips)

    def test_a_first_build_whose_optional_read_keeps_failing_publishes_without_it_on_the_third_pass(self):
        rig = Rig(self)
        rig.fake.override["/api/players/101/vitals"] = (503, {})
        rig.ask(SID_A)
        for _ in range(2):
            self.assertEqual(rig.run()["built"], 0)
        self.assertEqual(rig.rows(), [])
        self.assertEqual(rig.run()["built"], 1, rig.logbuf.getvalue())
        self.assertIn("event=built-degraded", rig.logbuf.getvalue())
        text = self.text(rig)
        for word in ("VehAaa", "BaseAaa", "OilAaa"):
            self.assertIn(word, text)
        self.assertEqual(rig.collector.blips, {})

    def test_a_first_build_that_failed_on_a_required_read_is_not_published_degraded(self):
        rig = Rig(self)
        rig.fake.override["/api/players/101/specs"] = (503, {})
        rig.ask(SID_A)
        for _ in range(3):
            rig.run()
        self.assertEqual(rig.rows(), [])
        self.assertIn("event=dropped why=retry", rig.logbuf.getvalue())
        self.assertNotIn("built-degraded", rig.logbuf.getvalue())

    def test_a_blip_is_forgotten_at_every_end_of_the_request_or_the_refresh(self):
        rig = Rig(self)
        rig.fake.override["/api/players/101/vitals"] = (503, {})
        rig.ask(SID_A)
        rig.run()
        self.assertEqual(len(rig.collector.blips), 1)
        del rig.fake.override["/api/players/101/vitals"]
        with open(rig.links, "w", encoding="utf-8") as f:  # the player now has a row: the request is simply answered
            json.dump({"links": [{"steam_id": SID_A, "dataset": "a" * 32 + ".json", "status": "active"}]}, f)
        rig.ask(SID_A)
        rig.run()
        self.assertEqual(rig.collector.blips, {})
        rig, path, complete = self.refreshed_rig()
        rig.fake.override["/api/players/101/vitals"] = (503, {})
        rig.ask(SID_A)
        rig.run()
        self.assertEqual(len(rig.collector.blips), 1)
        del rig.fake.override["/api/players/101/vitals"]
        rig.ask(SID_A)
        with mock.patch.object(hosted_collector.Collector, "sound_row", return_value=False):
            rig.run()  # the dataset is forgotten
        self.assertEqual(rig.collector.blips, {})

    def test_the_blip_table_drops_its_oldest_key_when_full(self):
        rig = Rig(self)
        collector = rig.start()
        with mock.patch.object(hosted_collector, "MAX_BLIP_KEYS", 3):
            for n in range(5):
                collector.blip(("s", "k%d" % n))
        self.assertEqual(list(collector.blips), [("s", "k2"), ("s", "k3"), ("s", "k4")])

    def test_a_transport_error_or_a_429_that_never_ends_on_the_name_search_logs_the_skip(self):
        rig, path, complete = self.refreshed_rig()
        rig.fake.override["/api/players/search?q=Aaa"] = (429, {}, [("retry-after", "1")])
        rig.ask(SID_A)
        self.assertEqual(rig.run()["refreshed"], 0)
        lines = [t for t in rig.logbuf.getvalue().splitlines() if "event=refresh-skipped" in t]
        self.assertEqual(len(lines), 1, rig.logbuf.getvalue())
        self.assertTrue(lines[0].endswith("why=ConsoleFailed"), lines[0])
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), complete)

    def test_a_key_the_console_refuses_during_a_build_is_fatal_not_a_degraded_pass(self):
        rig = Rig(self)
        rig.fake.override["/api/players/101/vitals"] = (401, {"error": "no"})
        rig.ask(SID_A)
        with self.assertRaises(hosted_collector.Fatal):
            rig.run()


class Listing(unittest.TestCase):
    """The console answers at most 50 rows per search and ignores paging: the list must still hold every player."""

    def crowd(self, rig, count):
        rig.fake.players = [("%d" % (1000 + i), "Fremen %s %d" % (chr(97 + i % 26), i)) for i in range(count)]
        rig.fake.platforms = {}

    def test_every_player_is_listed_though_the_console_answers_only_fifty_rows(self):
        rig = Rig(self)
        self.crowd(rig, 65)
        rig.ask(SID_A)
        rig.run()
        self.assertEqual(len(rig.collector.listing), 65)
        self.assertIn("event=listing listed=65 total=65", rig.logbuf.getvalue())
        self.assertNotIn("listing-incomplete", rig.logbuf.getvalue())

    def test_a_small_server_costs_one_search(self):
        rig = Rig(self)
        rig.ask(SID_A)
        rig.run()
        self.assertEqual(rig.fake.searches[0], "")
        self.assertFalse([q for q in rig.fake.searches if len(q) == 1])  # nothing was split: the first answer held everyone
        self.assertEqual(len(rig.collector.listing), 2)

    def test_a_query_that_fills_the_cap_is_split_by_one_more_character(self):
        rig = Rig(self)
        rig.fake.players = [("%d" % (2000 + i), "n%02d" % i) for i in range(40)]
        rig.fake.platforms = {}
        rig.fake.search_cap = 6
        with mock.patch.object(hosted_collector, "SEARCH_CAP", 6):
            rig.ask(SID_A)
            rig.run()
        self.assertEqual(len(rig.collector.listing), 40)
        self.assertTrue(any(len(q) == 2 for q in rig.fake.searches if q.startswith("n")))  # "n" filled the cap, so "n0", "n1"... were asked

    def test_a_list_short_of_the_consoles_total_is_said_so_and_bounded(self):
        rig = Rig(self)
        self.crowd(rig, 65)
        rig.fake.players.append(("9999", "魔法"))  # a name with none of the characters tried
        rig.ask(SID_A)
        rig.run()
        self.assertEqual(len(rig.collector.listing), 65)
        self.assertIn("event=listing-incomplete listed=65 total=66", rig.logbuf.getvalue())
        self.assertLessEqual(len(rig.fake.searches), hosted_collector.MAX_LIST_QUERIES)

    def test_a_console_without_totals_is_still_listed_by_the_cap(self):
        rig = Rig(self)
        self.crowd(rig, 65)
        rig.fake.search_cap = 50
        rig.fake.omit_totals = True
        rig.ask(SID_A)
        rig.run()
        self.assertEqual(len(rig.collector.listing), 65)
        self.assertIn("total=unknown", rig.logbuf.getvalue())


class Dropped(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(self)

    def test_hostile_spool_lines_never_become_work(self):
        rig = self.rig
        good = line(SID_A, rig.now)
        junk = [b"x" * 9000 + b"\n", b"not json\n", b"{}\n", b"[]\n", b"null\n", b'{"v":1,"t":%d,"s":"765611900000009999"}\n' % rig.now,
                b'{"v":1,"t":%d,"s":"7656119000000011"}\n' % rig.now,
                '{"v":1,"t":%d,"s":"%s"}\n'.encode("utf-8") % (rig.now, "７６５６１１９０００００００１１１".encode("utf-8")),
                b'{"v":1,"t":%d,"s":"\xd9\xa7\xd9\xa6\xd9\xa5\xd9\xa6\xd9\xa1\xd9\xa1\xd9\xa9\xd9\xa0\xd9\xa0\xd9\xa0\xd9\xa0\xd9\xa0\xd9\xa0\xd9\xa0\xd9\xa1\xd9\xa1\xd9\xa1"}\n' % rig.now,
                b'{"v":1,"t":%d,"s":"../../etc/passwd"}\n' % rig.now, b'{"v":1,"t":%d,"s":"..\\\\..\\\\x"}\n' % rig.now,
                b'{"v":1,"t":%d,"s":"%s/../x"}\n' % (rig.now, SID_A.encode()),
                b'{"v":1,"t":%d,"s":["%s"]}\n' % (rig.now, SID_A.encode()), b'{"v":2,"t":%d,"s":"%s"}\n' % (rig.now, SID_A.encode()),
                b'{"v":true,"t":%d,"s":"%s"}\n' % (rig.now, SID_A.encode()), b'{"v":1,"t":1.5e9,"s":"%s"}\n' % SID_A.encode(),
                b'{"v":1,"t":%d,"s":"%s","extra":1}\n' % (rig.now, SID_A.encode()), b'{"v":1,"t":%d}\n' % rig.now,
                b'{"v":1,"t":%d,"s":"%s"}\n' % (rig.now + 10 ** 7, SID_A.encode()), b'{"v":1,"t":%d,"s":"%s"}\n' % (rig.now - 10 ** 7, SID_A.encode()),
                b'{"v":1,"t":%d,"s":"%s\x00"}\n' % (rig.now, SID_A.encode()), b"\xff\xfe\x00\x01\n", b"[" * 5000 + b"\n",
                b'{"v":1,"t":%d,"s":"%s"}' % (rig.now, SID_A.encode()) + b" " * 300 + b"\n"]
        for item in junk:
            self.assertEqual(item.count(b"\n"), 1, item[:40])
            self.assertIsNone(hosted_spool.parse_line(item[:-1], int(rig.now)), item[:60])
        with open(os.path.join(rig.spool, hosted_spool.FILE), "wb") as f:
            f.write(b"".join(junk))
            f.write(good * 40)  # the one real request, 40 times
        collector = rig.start()
        kept, refused = collector.ingest()
        self.assertEqual(kept, 1)
        self.assertEqual(refused, len(junk))  # every junk line counted, none kept; the 40 copies of the real one are one request
        self.assertEqual([q["s"] for q in collector.queue], [SID_A])
        self.assertEqual(os.listdir(rig.spool), [hosted_spool.held_name(len(b"".join(junk)) + len(good) * 40)])  # the work file is held for one more pass (issue 309)

    def test_a_flood_is_bounded_in_the_queue_in_the_console_reads_and_in_the_builds(self):
        rig = self.rig
        with open(os.path.join(rig.spool, hosted_spool.FILE), "wb") as f:
            for n in range(5000):
                f.write(line("7656119" + "%010d" % (5000 + n), rig.now))
            f.write(line(SID_A, rig.now))
        collector = rig.start()
        kept, refused = collector.ingest()
        self.assertLessEqual(len(collector.queue), hosted_collector.MAX_QUEUE)
        self.assertGreater(refused, 0)
        collector.queue = [{"s": SID_A, "t": int(rig.now)}] + collector.queue  # in case the flood pushed the real one out
        counts = collector.run_once()
        self.assertLessEqual(counts["built"], 3)
        self.assertLessEqual(len(rig.fake.requests), 400)
        self.assertLessEqual(len(rig.rows()), 3)

    def test_builds_per_run_are_capped_and_the_rest_wait(self):
        rig = Rig(self, max_builds=1)
        rig.ask(SID_A, SID_B)
        counts = rig.run()
        self.assertEqual((counts["built"], counts["waiting"]), (1, 1))
        counts = rig.run()
        self.assertEqual((counts["built"], counts["waiting"]), (1, 0))
        self.assertEqual(len(rig.rows()), 2)

    def test_console_reads_per_run_are_capped_and_the_request_waits_until_the_profiles_are_read(self):
        rig = Rig(self, max_reads=2)
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual(counts["built"], 0)
        self.assertEqual(counts["waiting"], 1)
        self.assertLessEqual(len(rig.fake.requests), 3)
        for _ in range(4):
            rig.run()
        self.assertEqual([r["steam_id"] for r in rig.rows()], [SID_A])

    def test_a_player_who_already_has_a_row_is_not_built_again(self):
        rig = self.rig
        rig.ask(SID_A)
        rig.run()
        before = rig.dataset_texts()
        rig.now += hosted_collector.NEGATIVE["missing"] + 5
        rig.ask(SID_A)
        rig.run()
        self.assertEqual(rig.dataset_texts(), before)
        self.assertEqual(len(rig.rows()), 1)

    def test_an_old_request_is_stale(self):
        rig = self.rig
        collector = rig.start()
        collector.queue = [{"s": SID_A, "t": int(rig.now - hosted_spool.MAX_AGE - 10)}]
        counts = rig.run()
        self.assertEqual((counts["built"], counts["waiting"]), (0, 0))  # taken out of the queue at the start of the pass (issue 317): no console read, no line
        self.assertEqual((collector.queue, rig.fake.requests), ([], []))

    def test_a_symlink_in_place_of_the_spool_file_is_never_followed(self):
        rig = self.rig
        target = os.path.join(rig.work, "target.txt")
        with open(target, "wb") as f:
            f.write(line(SID_A, rig.now))
        try:
            os.symlink(target, os.path.join(rig.spool, hosted_spool.FILE))
        except (OSError, NotImplementedError, AttributeError):
            self.skipTest("no symbolic links here")
        counts = rig.run()
        self.assertEqual(counts["kept"], 0)
        with open(target, "rb") as f:
            self.assertEqual(f.read(), line(SID_A, rig.now))  # untouched
        self.assertEqual(rig.rows(), [])

    def test_a_pipe_in_place_of_the_spool_file_is_refused_at_once_on_both_sides_and_never_waited_on(self):
        rig = self.rig
        path = os.path.join(rig.spool, hosted_spool.FILE)
        try:
            os.mkfifo(path)
        except (OSError, NotImplementedError, AttributeError):
            self.skipTest("no named pipes here")
        started = time.time()
        self.assertEqual(hosted_spool.append(rig.spool, SID_A, rig.now), "error")  # the portal's side: no reader, so no wait
        counts = rig.run()  # the collector's side: it renames the pipe aside, opens it without waiting and refuses it
        self.assertLess(time.time() - started, 20)
        self.assertEqual((counts["kept"], counts["built"]), (0, 0))
        self.assertEqual(rig.rows(), [])
        self.assertFalse(os.path.lexists(os.path.join(rig.spool, hosted_spool.WORK)))

    def test_a_folder_in_place_of_the_spool_file_does_not_wedge_the_spool(self):
        rig = self.rig
        os.mkdir(os.path.join(rig.spool, hosted_spool.FILE))
        rig.run()
        self.assertFalse(os.path.lexists(os.path.join(rig.spool, hosted_spool.WORK)))
        rig.ask(SID_A)
        self.assertEqual(rig.run()["built"], 1)

    def test_a_failure_to_remember_is_forgotten_when_it_expires_so_the_memory_does_not_grow(self):
        rig = self.rig
        rig.ask(SID_C)
        rig.run()
        self.assertEqual(len(rig.collector.negative), 1)
        rig.now += hosted_collector.NEGATIVE["missing"] + 5
        rig.run()
        self.assertEqual(rig.collector.negative, {})

    def test_a_folder_the_collector_cannot_write_ends_the_pass_with_a_plain_word_and_keeps_the_request(self):
        rig = self.rig
        rig.ask(SID_A)
        collector = rig.start()
        real = hosted_pilot.atomic_write

        def denied(path, data, mode=None):
            if os.path.dirname(os.path.abspath(path)) == rig.datasets:
                raise OSError("denied")
            return real(path, data, mode)
        with mock.patch.object(hosted_pilot, "atomic_write", side_effect=denied):
            counts = rig.run()
        self.assertEqual(counts["built"], 0)
        self.assertIn("err=FilesFailed", rig.logbuf.getvalue())
        self.assertEqual(collector.fail_streak, 1)
        self.assertEqual([q["s"] for q in collector.queue], [SID_A])
        self.assertEqual(rig.rows(), [])
        self.assertEqual(rig.run()["built"], 1)  # and when the folder works again the request is answered

    def test_the_spool_cannot_name_a_path_the_collector_writes(self):
        rig = self.rig
        rig.ask(SID_A)
        before = set()
        for folder, dirs, files in os.walk(rig.work):
            before |= {os.path.join(folder, n) for n in files}
        rig.run()
        made = set()
        for folder, dirs, files in os.walk(rig.work):
            made |= {os.path.join(folder, n) for n in files}
        new = made - before
        allowed = (rig.datasets, os.path.dirname(rig.links), rig.workdir)
        for path in new:
            if os.path.dirname(path) == rig.spool:  # the one file the collector leaves in the spool folder: the held file, named by a number it computed (issue 309)
                self.assertIsNotNone(hosted_spool.held_offset(os.path.basename(path)), path)
            else:
                self.assertIn(os.path.dirname(path), allowed, path)
        self.assertFalse(any("passwd" in p for p in made))


class Never(unittest.TestCase):
    """A player who deleted their data is never built again, whatever the spool says."""

    def tombstone_for(self, rig, sid, pepper="a" * 64):
        rig.write_state({"revoked": [], "pepper": pepper, "tombstones": [hosted_pilot.tombstone(pepper, sid)]})

    def test_a_tombstoned_player_is_refused_before_the_console_is_asked_anything(self):
        rig = Rig(self)
        self.tombstone_for(rig, SID_A)
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual((counts["built"], counts["dropped"]), (0, 1))
        self.assertEqual(rig.fake.requests, [])
        self.assertEqual((rig.rows(), os.listdir(rig.datasets)), ([], []))
        self.assertIn("why=refused", rig.logbuf.getvalue())

    def test_a_tombstone_that_appears_while_the_data_is_being_built_is_honoured_at_the_last_moment(self):
        rig = Rig(self)
        rig.ask(SID_A)
        rig.start()
        real = rig.collector.build_dataset

        def build(reader, actor):
            text = real(reader, actor)
            self.tombstone_for(rig, SID_A)  # the player deletes their data (on another thread, in life) before the row is written
            return text
        rig.collector.build_dataset = build
        counts = rig.run()
        self.assertEqual(counts["built"], 0)
        self.assertEqual((rig.rows(), os.listdir(rig.datasets)), ([], []))  # the file written first was removed again

    def test_a_player_who_deleted_their_data_is_not_built_again_under_a_new_name_even_with_old_rows_frozen(self):
        rig = Rig(self)
        rig.ask(SID_A)
        rig.run()
        token = rig.rows()[0]["dataset"]
        # what the portal's unlink leaves: the token revoked, a tombstone, the file gone; the row stays and is frozen
        os.remove(os.path.join(rig.datasets, token))
        pepper = "b" * 64
        rig.write_state({"revoked": [token], "pepper": pepper, "tombstones": [hosted_pilot.tombstone(pepper, SID_A)]})
        rig.now += hosted_collector.NEGATIVE["missing"] + 5
        rig.ask(SID_A)
        rig.run()
        self.assertEqual(os.listdir(rig.datasets), [])
        self.assertEqual(len(rig.rows()), 1)

    def test_a_revoked_file_name_is_never_given_to_a_new_dataset(self):
        rig = Rig(self)
        stem = "c" * 32
        rig.write_state({"revoked": [stem + ".json"]})
        real = secrets.token_hex
        calls = []

        def token_hex(n=None):
            calls.append(n)
            return stem if len(calls) == 1 else real(n)
        rig.ask(SID_A)
        with mock.patch.object(hosted_collector.secrets, "token_hex", token_hex):
            rig.run()
        (row,) = rig.rows()
        self.assertNotEqual(row["dataset"], stem + ".json")
        self.assertGreaterEqual(len(calls), 2)

    def test_a_state_file_that_cannot_be_read_stops_the_run_and_keeps_the_request(self):
        rig = Rig(self)
        rig.start()
        rig.write_state({"revoked": "nope"})
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual((counts["built"], counts["waiting"]), (0, 1))
        self.assertEqual((rig.rows(), os.listdir(rig.datasets)), ([], []))
        self.assertIn("err=StateUnreadable", rig.logbuf.getvalue())

    def test_a_link_table_that_cannot_be_read_is_never_overwritten(self):
        rig = Rig(self)
        with open(rig.links, "w", encoding="utf-8") as f:
            f.write("{this is the operator's own table, damaged")
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual((counts["built"], counts["waiting"]), (0, 1))
        with open(rig.links, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{this is the operator's own table, damaged")
        self.assertEqual(os.listdir(rig.datasets), [])

    def test_the_operators_own_rows_and_other_keys_in_the_table_survive(self):
        rig = Rig(self)
        mine = {"steam_id": "7656119" + "0000000999", "dataset": "d" * 32 + ".json", "status": "active", "note": "by hand"}
        with open(rig.links, "w", encoding="utf-8") as f:
            json.dump({"links": [mine], "comment": "kept"}, f)
        rig.ask(SID_A)
        rig.run()
        with open(rig.links, encoding="utf-8") as f:
            value = json.load(f)
        self.assertEqual(value["links"][0], mine)
        self.assertEqual(value["comment"], "kept")
        self.assertEqual(len(value["links"]), 2)

    def test_a_refresh_never_writes_a_revoked_or_tombstoned_file_again(self):
        rig = Rig(self, refresh_hours=1)
        rig.ask(SID_A, SID_B)
        rig.run()
        rows = {r["steam_id"]: r["dataset"] for r in rig.rows()}
        before = {}
        for t in rows.values():
            with open(os.path.join(rig.datasets, t), "rb") as f:
                before[t] = f.read()
        rig.now += 2 * 3600
        pepper = "d" * 64
        rig.write_state({"revoked": [rows[SID_A]], "pepper": pepper, "tombstones": [hosted_pilot.tombstone(pepper, SID_B)]})
        os.remove(os.path.join(rig.datasets, rows[SID_A]))  # the portal deleted it
        rig.run()
        self.assertFalse(os.path.exists(os.path.join(rig.datasets, rows[SID_A])))  # not written back
        with open(os.path.join(rig.datasets, rows[SID_B]), "rb") as f:
            self.assertEqual(f.read(), before[rows[SID_B]])  # not rewritten
        self.assertEqual(rig.collector.built, {})  # both forgotten

    def test_a_refresh_rewrites_the_same_file_name_for_a_linked_player(self):
        rig = Rig(self, refresh_hours=1)
        rig.ask(SID_A)
        rig.run()
        (row,) = rig.rows()
        path = os.path.join(rig.datasets, row["dataset"])
        with open(path, "w", encoding="utf-8") as f:
            f.write("{}")
        rig.now += 2 * 3600
        counts = rig.run()
        self.assertEqual(counts["refreshed"], 1)
        self.assertEqual(os.listdir(rig.datasets), [row["dataset"]])
        with open(path, encoding="utf-8") as f:
            self.assertIn("BaseAaa", f.read())
        self.assertEqual(len(rig.rows()), 1)


class AdoptHandMadeDatasets(unittest.TestCase):
    """Issue 71: a dataset the collector did not build (the operator's hand-made first one) is refreshed too."""

    def hand_made(self, rig, with_status=False):
        """Build SID_A's dataset, then make the collector forget it, as if it had been made by hand."""
        rig.ask(SID_A)
        rig.run()
        (row,) = rig.rows()
        rig.collector.built.clear()
        if not with_status:
            row.pop("status", None)
            row.pop("note", None)
        with open(rig.links, "w", encoding="utf-8") as f:
            json.dump({"links": [row]}, f)
        return row

    def test_an_old_hand_made_dataset_is_adopted_and_refreshed_at_once(self):
        rig = Rig(self, refresh_hours=1)
        row = self.hand_made(rig)
        path = os.path.join(rig.datasets, row["dataset"])
        with open(path, "w", encoding="utf-8") as f:
            f.write("{}")
        rig.now += 2 * 3600
        os.utime(path, (rig.now - 3 * 3600, rig.now - 3 * 3600))
        counts = rig.run()
        self.assertEqual((counts["adopted"], counts["refreshed"]), (1, 1))
        with open(path, encoding="utf-8") as f:
            self.assertIn("BaseAaa", f.read())
        self.assertEqual(rig.rows()[0], {k: row[k] for k in row})  # the link table is untouched

    def test_a_young_dataset_is_adopted_but_waits_its_turn(self):
        rig = Rig(self, refresh_hours=1)
        row = self.hand_made(rig)
        rig.now = os.stat(os.path.join(rig.datasets, row["dataset"])).st_mtime + 60
        counts = rig.run()
        self.assertEqual((counts["adopted"], counts["refreshed"]), (1, 0))
        self.assertIn(row["dataset"], rig.collector.built)

    def test_nothing_is_adopted_without_a_refresh_age(self):
        rig = Rig(self, refresh_hours=0)
        self.hand_made(rig)
        self.assertEqual(rig.run()["adopted"], 0)
        self.assertEqual(rig.collector.built, {})

    def test_two_rows_for_one_steam_id_are_left_alone(self):
        rig = Rig(self, refresh_hours=1)
        row = self.hand_made(rig)
        other = rig.collector.new_token(set(), [row])
        shutil.copy(os.path.join(rig.datasets, row["dataset"]), os.path.join(rig.datasets, other))
        with open(rig.links, "w", encoding="utf-8") as f:
            json.dump({"links": [row, {"steam_id": row["steam_id"], "dataset": other}]}, f)
        rig.now += 2 * 3600
        self.assertEqual(rig.run()["adopted"], 0)

    def test_a_steam_id_with_two_characters_is_left_alone(self):
        rig = Rig(self, refresh_hours=1)
        self.hand_made(rig)
        rig.fake.platforms["102"] = {"platform_id": SID_A, "platform_name": "Steam"}
        rig.collector.profiles.clear()
        rig.now += 2 * 3600
        self.assertEqual(rig.run()["adopted"], 0)

    def test_disputed_revoked_tombstoned_and_missing_files_are_not_adopted(self):
        rig = Rig(self, refresh_hours=1)
        row = self.hand_made(rig)
        rig.now += 2 * 3600
        with open(rig.links, "w", encoding="utf-8") as f:
            json.dump({"links": [dict(row, status="disputed")]}, f)
        self.assertEqual(rig.run()["adopted"], 0)
        with open(rig.links, "w", encoding="utf-8") as f:
            json.dump({"links": [row]}, f)
        rig.write_state({"revoked": [row["dataset"]]})
        self.assertEqual(rig.run()["adopted"], 0)
        pepper = "e" * 64
        rig.write_state({"revoked": [], "pepper": pepper, "tombstones": [hosted_pilot.tombstone(pepper, SID_A)]})
        self.assertEqual(rig.run()["adopted"], 0)
        rig.write_state({"revoked": []})
        os.remove(os.path.join(rig.datasets, row["dataset"]))
        self.assertEqual(rig.run()["adopted"], 0)
        self.assertEqual(rig.collector.built, {})

    def test_a_refresh_does_not_take_a_character_that_now_belongs_to_someone_else(self):
        rig = Rig(self, refresh_hours=1)
        row = self.hand_made(rig)
        path = os.path.join(rig.datasets, row["dataset"])
        with open(path, "w", encoding="utf-8") as f:
            f.write("{}")
        rig.collector.built[row["dataset"]] = {"actor": "101", "at": int(rig.now) - 5 * 3600}  # known to the collector, and due
        rig.fake.platforms["101"] = {"platform_id": SID_B, "platform_name": "Steam"}  # the character moved to another account
        rig.collector.profiles.clear()
        counts = rig.run()
        self.assertEqual(counts["refreshed"], 0)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{}")
        self.assertNotIn(row["dataset"], rig.collector.built)  # forgotten
        self.assertIn(row["dataset"], rig.collector.dropped)

    def test_a_forgotten_dataset_is_not_adopted_again_for_another_character(self):
        rig = Rig(self, refresh_hours=1)
        row = self.hand_made(rig)
        rig.collector.built[row["dataset"]] = {"actor": "101", "at": int(rig.now) - 5 * 3600}
        rig.fake.platforms["101"] = {"platform_id": SID_B, "platform_name": "Steam"}
        rig.fake.platforms["103"] = {"platform_id": SID_A, "platform_name": "Steam"}
        rig.fake.players.append(("103", "Ccc"))
        rig.collector.profiles.clear()
        rig.run()
        rig.now += 3 * 3600
        rig.collector.listing_at = 0.0
        self.assertEqual(rig.run()["adopted"], 0)

    def test_a_frozen_steam_id_is_not_adopted_or_refreshed(self):
        rig = Rig(self, refresh_hours=1)
        row = self.hand_made(rig)
        sibling = dict(row, dataset="1" * 32 + ".json", status="disputed")
        with open(rig.links, "w", encoding="utf-8") as f:
            json.dump({"links": [row, sibling]}, f)
        rig.now += 2 * 3600
        self.assertEqual(rig.run()["adopted"], 0)
        # and a dataset the collector already knows is not rewritten while its Steam id is frozen
        path = os.path.join(rig.datasets, row["dataset"])
        with open(path, "w", encoding="utf-8") as f:
            f.write("{}")
        rig.collector.built[row["dataset"]] = {"actor": "101", "at": int(rig.now) - 5 * 3600}
        self.assertEqual(rig.run()["refreshed"], 0)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{}")

    def test_a_token_named_by_two_rows_is_not_adopted(self):
        rig = Rig(self, refresh_hours=1)
        row = self.hand_made(rig)
        with open(rig.links, "w", encoding="utf-8") as f:
            json.dump({"links": [row, {"steam_id": SID_B, "dataset": row["dataset"]}]}, f)
        rig.now += 2 * 3600
        self.assertEqual(rig.run()["adopted"], 0)
        self.assertEqual(rig.collector.built, {})

    def test_a_link_row_changed_during_the_build_means_nothing_is_written(self):
        rig = Rig(self, refresh_hours=1)
        row = self.hand_made(rig)
        path = os.path.join(rig.datasets, row["dataset"])
        with open(path, "w", encoding="utf-8") as f:
            f.write("{}")
        rig.collector.built[row["dataset"]] = {"actor": "101", "at": int(rig.now) - 5 * 3600}
        real = rig.collector.build_dataset

        def build_then_dispute(reader, actor):
            text = real(reader, actor)
            with open(rig.links, "w", encoding="utf-8") as f:  # the file stays; only the row changes while the build runs
                json.dump({"links": [dict(row, status="disputed")]}, f)
            return text
        rig.collector.build_dataset = build_then_dispute
        self.assertEqual(rig.run()["refreshed"], 0)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{}")

    def test_a_player_the_portal_freezes_because_another_id_claims_one_of_their_datasets_is_not_refreshed(self):
        rig = Rig(self, refresh_hours=1)
        row = self.hand_made(rig)
        other = "2" * 32 + ".json"
        path = os.path.join(rig.datasets, row["dataset"])
        with open(path, "w", encoding="utf-8") as f:
            f.write("{}")
        with open(rig.links, "w", encoding="utf-8") as f:
            json.dump({"links": [row, {"steam_id": SID_A, "dataset": other}, {"steam_id": SID_B, "dataset": other}]}, f)
        rig.collector.built[row["dataset"]] = {"actor": "101", "at": int(rig.now) - 5 * 3600}
        self.assertEqual(rig.run()["refreshed"], 0)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{}")

    def test_a_player_with_several_active_rows_of_their_own_is_still_refreshed(self):
        rig = Rig(self, refresh_hours=1)
        row = self.hand_made(rig)
        other = "3" * 32 + ".json"
        path = os.path.join(rig.datasets, row["dataset"])
        with open(path, "w", encoding="utf-8") as f:
            f.write("{}")
        with open(rig.links, "w", encoding="utf-8") as f:
            json.dump({"links": [row, {"steam_id": SID_A, "dataset": other, "status": "active"}]}, f)
        rig.collector.built[row["dataset"]] = {"actor": "101", "at": int(rig.now) - 5 * 3600}
        self.assertEqual(rig.run()["refreshed"], 1)

    def test_a_short_listing_does_not_make_the_collector_forget_a_dataset(self):
        rig = Rig(self, refresh_hours=1)
        row = self.hand_made(rig)
        rig.collector.built[row["dataset"]] = {"actor": "101", "at": int(rig.now) - 5 * 3600}
        rig.fake.players = [("102", "Bbb")]  # the listing does not show character 101 right now
        rig.collector.listing_at = 0.0
        rig.run()
        self.assertIn(row["dataset"], rig.collector.built)
        self.assertNotIn(row["dataset"], rig.collector.dropped)

    def test_a_player_that_cannot_be_adopted_costs_no_console_reads_on_every_pass(self):
        rig = Rig(self, refresh_hours=1)
        self.hand_made(rig)
        rig.fake.platforms["102"] = {"platform_id": SID_A, "platform_name": "Steam"}  # two characters: ambiguous
        rig.collector.profiles.clear()
        calls = []
        real = rig.collector.refresh_listing
        rig.collector.refresh_listing = lambda reader: (calls.append(1), real(reader))[1]
        rig.run()
        first = len(calls)
        self.assertGreaterEqual(first, 1)
        for _ in range(3):
            rig.now += rig.collector.list_ttl + 1  # past the listing's own cache time, inside the skip time
            rig.run()
        self.assertEqual(len(calls), first)


class RefreshWhenOpened(unittest.TestCase):
    """Issue 71: the portal asks (the same spool line) when a linked player opens the page; the collector rebuilds that player's
    data if it is old enough, with every check the periodic refresh has."""

    def built(self, rig):
        rig.ask(SID_A)
        rig.run()
        (row,) = rig.rows()
        path = os.path.join(rig.datasets, row["dataset"])
        with open(path, "w", encoding="utf-8") as f:
            f.write("{}")
        return row, path

    def content(self, path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    def test_an_old_dataset_is_rebuilt_when_its_player_asks(self):
        rig = Rig(self, refresh_hours=24)
        row, path = self.built(rig)
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual((counts["refreshed"], counts["built"]), (1, 0))
        self.assertIn("BaseAaa", self.content(path))
        self.assertEqual(len(rig.rows()), 1)  # the link table is untouched

    def test_a_young_dataset_is_left_alone_however_often_the_player_asks(self):
        rig = Rig(self, refresh_hours=24)
        row, path = self.built(rig)
        rig.now += hosted_collector.OPEN_REFRESH_MIN - 10
        for _ in range(3):
            rig.ask(SID_A)
            self.assertEqual(rig.run()["refreshed"], 0)
        self.assertEqual(self.content(path), "{}")

    def test_a_player_cannot_make_the_console_be_read_more_often_than_the_minimum(self):
        rig = Rig(self, refresh_hours=24)
        row, path = self.built(rig)
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        rig.ask(SID_A)
        self.assertEqual(rig.run()["refreshed"], 1)
        with open(path, "w", encoding="utf-8") as f:
            f.write("{}")
        rig.now += 30
        rig.ask(SID_A)
        self.assertEqual(rig.run()["refreshed"], 0)
        self.assertEqual(self.content(path), "{}")

    def test_a_hand_made_dataset_is_adopted_then_rebuilt_in_the_same_pass(self):
        rig = Rig(self, refresh_hours=24)
        row, path = self.built(rig)
        rig.collector.built.clear()
        os.utime(path, (rig.now - 3600, rig.now - 3600))
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual((counts["adopted"], counts["refreshed"]), (1, 1))
        self.assertIn("BaseAaa", self.content(path))

    def test_a_dataset_the_collector_does_not_know_is_not_touched(self):
        rig = Rig(self, refresh_hours=24)
        row, path = self.built(rig)
        rig.collector.built.clear()
        rig.fake.platforms["102"] = {"platform_id": SID_A, "platform_name": "Steam"}  # ambiguous: cannot be adopted
        rig.collector.profiles.clear()
        rig.now += 3600
        rig.ask(SID_A)
        self.assertEqual(rig.run()["refreshed"], 0)
        self.assertEqual(self.content(path), "{}")

    def test_with_refreshing_off_an_ask_rebuilds_nothing(self):
        rig = Rig(self, refresh_hours=0)
        row, path = self.built(rig)
        rig.now += 3600
        rig.ask(SID_A)
        self.assertEqual(rig.run()["refreshed"], 0)
        self.assertEqual(self.content(path), "{}")

    def test_a_character_that_owns_no_base_is_still_refreshed_with_its_own_data(self):
        """Issue 92: the operator's bases belong to another player id; his character must still get fresh data, with no storage."""
        rig = Rig(self, refresh_hours=24)
        row, path = self.built(rig)
        rig.fake.rosters = {5: [("999", 1)], 8: [("102", 1)]}  # the viewer's base is owned by an id that is not in the player list
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual(counts["refreshed"], 1, rig.logbuf.getvalue())
        text = self.content(path)
        self.assertNotIn("OilAaa", text)  # no storage: the viewer owns no base the console can show
        self.assertNotIn("BoxAaa", text)
        self.assertNotIn("event=refresh-skipped", rig.logbuf.getvalue())
        self.assertEqual(json.loads(text)["player"]["overview"]["characterName"], "Aaa")  # the rest of the character is fresh

    def test_a_first_time_player_who_owns_no_base_gets_a_dataset_too(self):
        rig = Rig(self)
        rig.fake.rosters = {5: [("999", 1)], 8: [("102", 1)]}
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual(counts["built"], 1, rig.logbuf.getvalue())
        (row,) = rig.rows()
        text = self.content(os.path.join(rig.datasets, row["dataset"]))
        self.assertNotIn("OilAaa", text)
        self.assertNotIn("SpiceBbb", text)  # another player's storage never appears
        self.assertNotIn("BaseBbb", text)

    def test_a_shared_name_with_no_base_of_this_id_is_built_from_the_pinned_reads_alone(self):
        """Issue 92 review, redone for the Steam-id rule: the tabs are read by the matched actor id, so a name another player shares
        no longer makes the viewer's data unprovable. The namesake's data is still never in the file."""
        rig = Rig(self, refresh_hours=24)
        row, path = self.built(rig)
        rig.fake.players = [("101", "Aaa"), ("103", "Aaa"), ("102", "Bbb")]
        rig.fake.platforms["103"] = {"platform_id": "7656119" + "0000000999", "platform_name": "Steam"}
        rig.fake.rosters = {5: [("999", 1)], 8: [("102", 1)]}
        rig.collector.profiles.clear()
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        rig.ask(SID_A)
        self.assertEqual(rig.run()["refreshed"], 1)
        text = self.content(path)
        self.assertIn("VehAaa", text)
        self.assertNotIn("BaseBbb", text)
        self.assertNotIn("refresh-skipped", rig.logbuf.getvalue())
        self.assertIn("event=built-without-bases", rig.logbuf.getvalue())

    def test_a_built_dataset_carries_the_storage_of_the_viewers_bases_and_no_ids(self):
        """Issue 99: bases -> storage for the hosted Storage tab, from the same reads, with no base or box id."""
        rig = Rig(self)
        rig.ask(SID_A)
        rig.run()
        (row,) = rig.rows()
        data = json.loads(self.content(os.path.join(rig.datasets, row["dataset"])))
        (base,) = data["player"]["storage"]["bases"]
        self.assertEqual(base["name"], "BaseAaa")
        (box,) = base["containers"]
        self.assertEqual(box["name"], "BoxAaa")
        self.assertEqual([(i["item"], i["quantity"]) for i in box["items"]], [("OilAaa", 12)])
        text = json.dumps(data)
        for private in ("987601", "BoxBbb", "SpiceBbb", "partitionId", "baseId", "containerId"):
            self.assertNotIn(private, text)

    def test_a_dataset_built_without_bases_is_logged(self):
        rig = Rig(self)
        rig.fake.rosters = {5: [("999", 1)], 8: [("102", 1)]}
        rig.ask(SID_A)
        rig.run()
        self.assertIn("event=built-without-bases", rig.logbuf.getvalue())

    def test_a_refresh_that_gives_up_says_why_in_one_word(self):
        """Issue 89: a refresh that is skipped is logged with a fixed word and nothing else, so a stale dataset can be diagnosed."""
        rig = Rig(self, refresh_hours=24)
        row, path = self.built(rig)
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        with mock.patch.object(hosted_collector.Collector, "build_dataset", side_effect=hosted_collector.Unbuildable("Unusable")):
            rig.ask(SID_A)
            self.assertEqual(rig.run()["refreshed"], 0)
        self.assertIn("event=refresh-skipped why=Unusable", rig.logbuf.getvalue())
        self.assertEqual(self.content(path), "{}")

    def test_a_character_the_console_no_longer_lists_is_logged_as_not_listed(self):
        rig = Rig(self, refresh_hours=24)
        row, path = self.built(rig)
        rig.now += rig.collector.list_ttl + 1  # the list is read again (it is reused for a little longer than a pass and the wait after it) and the refresh is due
        rig.fake.players = []
        rig.ask(SID_A)
        self.assertEqual(rig.run()["refreshed"], 0)
        self.assertIn("event=refresh-skipped why=NotListed", rig.logbuf.getvalue())
        self.assertEqual(self.content(path), "{}")

    def gave_up(self, *patches):
        """A built dataset whose player opens the page, with the patches in force while the pass runs: (rig, path, the log's
        refresh-skipped lines)."""
        rig = Rig(self, refresh_hours=24)
        row, path = self.built(rig)
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        rig.ask(SID_A)
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            rig.run()
        return rig, path, [t for t in rig.logbuf.getvalue().splitlines() if "event=refresh-skipped" in t]

    def test_every_skip_reason_is_logged_once_with_its_word_and_no_data(self):
        """Issue 89: one fixed-shape line per skipped refresh, the reason one word of SKIP_REASONS, the old file kept."""
        console, collector = hosted_collector.console_api, hosted_collector.Collector
        cases = {
            "NotListed": [mock.patch.object(collector, "refresh_listing", lambda self, reader: setattr(self, "listing", {}))],
            "ReadsRanOut": [mock.patch.object(collector, "read_profiles", return_value=False)],
            "NameMoved": [mock.patch.object(console, "_find_player", return_value=("999", {}))],
            "TooLarge": [mock.patch.object(console, "fetch", side_effect=hosted_collector.Budget())],
            "ConsoleAnswer": [mock.patch.object(console, "fetch", side_effect=console.ConsoleError("odd answer for Aaa 101"))],
            "Unusable": [mock.patch.object(console, "fetch", side_effect=KeyError("Aaa"))],
            "Degraded": [mock.patch.object(collector, "build_dataset", side_effect=hosted_collector.Transient("Degraded"))],
            "ConsoleFailed": [mock.patch.object(collector, "build_dataset", side_effect=hosted_collector.Transient("ConsoleFailed"))],
        }
        self.assertEqual(set(cases) | {"Forgotten", "SetAside", "TimeUp", "SlowDown", "Poorer"}, set(hosted_collector.SKIP_REASONS))  # these have tests of their own
        for why, patches in cases.items():
            with self.subTest(why):
                rig, path, lines = self.gave_up(*patches)
                self.assertEqual(len(lines), 1, rig.logbuf.getvalue())
                self.assertTrue(lines[0].endswith("event=refresh-skipped why=%s" % why), lines[0])
                self.assertRegex(lines[0], hosted_collector.Log.LINE.pattern)
                for word in ("Aaa", "Bbb", "101", "102", "999", "odd answer", SID_A, rig.work, "127.0.0.1", ".json"):
                    self.assertNotIn(word, lines[0])
                self.assertEqual(self.content(path), "{}")

    def test_a_refresh_that_runs_out_of_reads_while_listing_says_so(self):
        rig, path, lines = self.gave_up(mock.patch.object(hosted_collector.Collector, "refresh_listing",
                                                          side_effect=hosted_collector.Budget()))
        self.assertEqual(len(lines), 1, rig.logbuf.getvalue())
        self.assertTrue(lines[0].endswith("why=ReadsRanOut"), lines[0])
        self.assertEqual(self.content(path), "{}")

    def test_a_dataset_the_portals_files_no_longer_support_is_forgotten_with_a_line(self):
        rig, path, lines = self.gave_up(mock.patch.object(hosted_collector.Collector, "sound_row", return_value=False))
        self.assertEqual(len(lines), 1, rig.logbuf.getvalue())
        self.assertTrue(lines[0].endswith("why=Forgotten"), lines[0])

    def test_a_word_outside_the_fixed_set_is_logged_as_unusable(self):
        rig = Rig(self)
        rig.start().skipped("Aaa 101 /some/path")
        self.assertRegex(rig.logbuf.getvalue(), r"event=refresh-skipped why=Unusable\n$")

    def test_a_refresh_that_succeeds_logs_no_skip_line(self):
        rig, path, lines = self.gave_up()
        self.assertEqual(lines, [])
        self.assertIn("BaseAaa", self.content(path))

    def test_the_operators_player_ids_in_the_link_row_reach_the_fetch(self):
        """Issue 97: "player_ids" in a link row (written by the operator) are passed to the fetch as further ids of the viewer."""
        rig = Rig(self, refresh_hours=24)
        row, path = self.built(rig)
        with open(rig.links, "w", encoding="utf-8") as f:
            json.dump({"links": [dict(row, player_ids=["999"])]}, f)
        rig.fake.rosters = {5: [("999", 1)], 8: [("102", 1)]}
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        seen = []
        real = hosted_collector.console_api.fetch

        def spy(*args, **kwargs):
            seen.append(kwargs.get("also_ids"))
            return real(*args, **kwargs)
        with mock.patch.object(hosted_collector.console_api, "fetch", side_effect=spy):
            rig.ask(SID_A)
            self.assertEqual(rig.run()["refreshed"], 1, rig.logbuf.getvalue())
        self.assertEqual(seen, [("999",)])
        self.assertNotIn("event=built-without-bases", rig.logbuf.getvalue())  # the base owned by that id was found

    def test_the_controller_the_console_names_is_used_without_any_link_row_field(self):
        """Issue 97: the console's specs answer ties the character to its controller; bases are owned by the controller."""
        rig = Rig(self, refresh_hours=24)
        row, path = self.built(rig)
        specs = dict(fake_console.TAB_ROUTES["specs"], player={"actorId": 101, "controllerId": 999})
        rig.fake.rosters = {5: [("999", 1)], 8: [("102", 1)]}
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        seen = []
        real = hosted_collector.console_api.fetch

        def spy(*args, **kwargs):
            seen.append(kwargs.get("also_ids"))
            return real(*args, **kwargs)
        with mock.patch.dict(fake_console.TAB_ROUTES, {"specs": specs}),                 mock.patch.object(hosted_collector.console_api, "fetch", side_effect=spy):
            rig.ask(SID_A)
            self.assertEqual(rig.run()["refreshed"], 1, rig.logbuf.getvalue())
        self.assertEqual(seen, [("999",)])
        self.assertNotIn("event=built-without-bases", rig.logbuf.getvalue())

    def test_a_failed_specs_read_skips_the_rebuild_and_keeps_the_good_dataset(self):
        """Issue 97 review: if the controller id cannot be asked for, the old file stays; a bases-less rebuild must not replace it."""
        rig = Rig(self, refresh_hours=24)
        row, path = self.built(rig)
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        with mock.patch.object(hosted_collector.console_api, "controller_ids", side_effect=hosted_collector.console_api.ConsoleError("down")):
            rig.ask(SID_A)
            rig.run()
        self.assertEqual(self.content(path), "{}")  # the marker the test wrote into the dataset is still there: nothing was rewritten
        self.assertNotIn("event=built-without-bases", rig.logbuf.getvalue())

    def test_a_controller_that_is_another_listed_character_is_not_used(self):
        rig = Rig(self, refresh_hours=24)
        row, path = self.built(rig)
        specs = dict(fake_console.TAB_ROUTES["specs"], player={"actorId": 101, "controllerId": 102})  # 102 is Bbb's own id
        rig.fake.rosters = {5: [("102", 1)], 8: [("102", 1)]}
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        seen = []
        real = hosted_collector.console_api.fetch

        def spy(*args, **kwargs):
            seen.append(kwargs.get("also_ids"))
            return real(*args, **kwargs)
        with mock.patch.dict(fake_console.TAB_ROUTES, {"specs": specs}),                 mock.patch.object(hosted_collector.console_api, "fetch", side_effect=spy):
            rig.ask(SID_A)
            rig.run()
        self.assertEqual(seen, [()])

    def test_player_ids_of_a_row_survive_when_another_player_is_published(self):
        """Issue 97: the collector adds rows to the link table but never rewrites the operator's fields in the others."""
        rig = Rig(self, refresh_hours=24)
        row, path = self.built(rig)
        with open(rig.links, "w", encoding="utf-8") as f:
            json.dump({"links": [dict(row, player_ids=["999"])]}, f)
        rig.ask(SID_B)
        rig.run()
        with open(rig.links, encoding="utf-8") as f:
            rows = json.load(f)["links"]
        self.assertEqual(len(rows), 2)
        mine = [r for r in rows if r["steam_id"] == SID_A]
        self.assertEqual(mine[0].get("player_ids"), ["999"])

    def test_only_safe_player_ids_of_a_link_row_are_used(self):
        rig = Rig(self, refresh_hours=24)
        rig.ask(SID_A)
        rig.run()  # the listing is loaded
        c = rig.collector
        actor = "101"
        for ids, expected in ((["999"], ("999",)), (["999", "999"], ("999", "999")), ("999", ()), ([999], ()), (["x"], ()), ([""], ()),
                              (["101"], ()), (["102"], ()), (["1", "2", "3", "4"], ("1", "2", "3")), (["0000000000000000"], ()), (["0101"], ()), (["0102"], ()), (["00999"], ("999",)), (None, ())):
            self.assertEqual(c.aliases_for({"player_ids": ids}, actor) if ids is not None else c.aliases_for({}, actor), expected, ids)
        self.assertEqual(c.aliases_for(None, actor), ())

    def test_an_old_ask_is_not_worth_a_console_read(self):
        rig = Rig(self, refresh_hours=24)
        row, path = self.built(rig)
        rig.now += 3600
        rig.collector.queue = [{"s": SID_A, "t": int(rig.now - hosted_collector.OPEN_REQUEST_MAX_AGE - 60)}]  # waited in the queue
        self.assertEqual(rig.run()["refreshed"], 0)
        self.assertEqual(self.content(path), "{}")

    def test_a_revoked_or_tombstoned_player_is_not_rebuilt_when_asking(self):
        rig = Rig(self, refresh_hours=24)
        row, path = self.built(rig)
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        pepper = "f" * 64
        rig.write_state({"revoked": [], "pepper": pepper, "tombstones": [hosted_pilot.tombstone(pepper, SID_A)]})
        rig.ask(SID_A)
        self.assertEqual(rig.run()["refreshed"], 0)
        self.assertEqual(self.content(path), "{}")  # (the request is refused at once; the periodic refresh forgets the dataset later)

    def test_another_players_ask_does_not_touch_this_players_file(self):
        rig = Rig(self, refresh_hours=24)
        row, path = self.built(rig)
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        rig.ask(SID_B)  # builds Bbb's data; Aaa's file stays as it was
        rig.run()
        self.assertEqual(self.content(path), "{}")

    def test_two_link_rows_for_the_same_dataset_do_not_crash_the_pass(self):
        rig = Rig(self, refresh_hours=24)
        row, path = self.built(rig)
        with open(rig.links, "w", encoding="utf-8") as f:
            json.dump({"links": [row, dict(row)]}, f)
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        rig.ask(SID_A)
        rig.run()
        self.assertNotIn("err=Unexpected", rig.logbuf.getvalue())
        self.assertEqual(self.content(path), "{}")  # a token two rows name is frozen: not rewritten

    def test_a_first_time_player_is_served_before_a_refresh_ask_when_builds_are_limited(self):
        rig = Rig(self, refresh_hours=24, max_builds=1)
        row, path = self.built(rig)
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        rig.ask(SID_A, SID_B)  # Aaa asks to refresh (first in the file), Bbb is new
        counts = rig.run()
        self.assertEqual((counts["built"], counts["refreshed"]), (1, 0))
        self.assertTrue(any(r["steam_id"] == SID_B for r in rig.rows()))
        self.assertEqual(self.content(path), "{}")

    def test_an_old_ask_in_the_spool_is_answered_at_once_and_never_queued(self):
        rig = Rig(self, refresh_hours=24)
        row, path = self.built(rig)
        rig.now += 3600
        with open(os.path.join(rig.spool, hosted_spool.FILE), "ab") as f:
            f.write(line(SID_A, rig.now - hosted_collector.OPEN_REQUEST_MAX_AGE - 60))  # written long ago, read only now
        counts = rig.run()
        self.assertEqual((counts["kept"], counts["refreshed"]), (0, 0))
        self.assertEqual(rig.collector.queue, [])
        self.assertEqual(self.content(path), "{}")

    def test_an_old_refresh_ask_that_was_already_waiting_is_removed(self):
        rig = Rig(self, refresh_hours=24)
        row, path = self.built(rig)
        rig.now += 3600
        rig.collector.queue = [{"s": SID_A, "t": int(rig.now - hosted_collector.OPEN_REQUEST_MAX_AGE - 60)}]
        rig.collector.ingest()
        self.assertEqual(rig.collector.queue, [])

    def test_a_flood_of_refresh_asks_leaves_room_for_first_time_players(self):
        rig = Rig(self, refresh_hours=24)
        rows = [{"steam_id": "7656119%010d" % n, "dataset": "%032x.json" % n, "status": "active"}
                for n in range(hosted_collector.MAX_REFRESH_QUEUE + 20)]
        with open(rig.links, "w", encoding="utf-8") as f:
            json.dump({"links": rows}, f)
        rig.ask(*[r["steam_id"] for r in rows], SID_B)  # SID_B has no row: a first-time player
        rig.start()
        kept, refused = rig.collector.ingest()
        self.assertEqual(kept, hosted_collector.MAX_REFRESH_QUEUE + 1)
        self.assertTrue(any(q["s"] == SID_B for q in rig.collector.queue))

    def test_the_builds_left_in_the_pass_limit_a_refresh_ask(self):
        rig = Rig(self, refresh_hours=24)
        row, path = self.built(rig)
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        collector = rig.collector
        _, rows = collector.link_table()
        reader = collector.make_reader()
        result = collector.handle({"s": SID_A, "t": int(rig.now)}, reader, 0)  # no builds left in this pass
        self.assertEqual((result, collector.open_tried), ("linked", 0))
        self.assertEqual(self.content(path), "{}")

    def test_a_refresh_that_was_tried_and_failed_still_counts_and_is_not_a_dropped_request(self):
        rig = Rig(self, refresh_hours=24)
        row, path = self.built(rig)
        rig.now += hosted_collector.OPEN_REFRESH_MIN + 1
        rig.fake.players = [("102", "Bbb")]  # Aaa is not on the console's list any more: the refresh cannot be made
        rig.collector.listing_at = 0
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual((counts["dropped"], counts["refreshed"]), (0, 0))
        self.assertEqual(rig.collector.open_tried, 1)
        self.assertNotIn("event=dropped", rig.logbuf.getvalue())
        self.assertEqual(self.content(path), "{}")


class ConsoleTrouble(unittest.TestCase):
    def test_a_failing_console_keeps_the_request_and_the_next_pass_waits_longer(self):
        rig = Rig(self)
        rig.fake.override["/api/players/search"] = (500, {})
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual((counts["built"], counts["waiting"]), (0, 1))
        self.assertEqual(rig.collector.delay(60), 120)
        rig.run()
        self.assertEqual(rig.collector.delay(60), 240)
        del rig.fake.override["/api/players/search"]
        counts = rig.run()
        self.assertEqual(counts["built"], 1)
        self.assertEqual(rig.collector.delay(60), 60)

    def test_a_console_that_cannot_be_reached_does_not_crash_the_collector(self):
        rig = Rig(self)
        rig.start()
        rig.fake.close()
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual((counts["built"], counts["waiting"]), (0, 1))
        self.assertEqual(rig.collector.fail_streak, 1)
        rig.fake = FakeConsole()  # so the cleanup has something to close
        self.addCleanup(rig.fake.close)

    def test_a_429_makes_the_client_wait_as_asked_and_the_pass_goes_on(self):
        rig = Rig(self)
        rig.fake.limit_once = True
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual(counts["built"], 1)
        self.assertIn(3, rig.sleeps)  # the console's retry-after

    def test_a_console_that_keeps_saying_429_ends_the_pass_without_building(self):
        rig = Rig(self)
        rig.fake.override["/api/players/search"] = (429, {}, [("retry-after", "1")])
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual((counts["built"], counts["waiting"]), (0, 1))
        self.assertEqual(rig.collector.fail_streak, 1)

    def test_a_key_the_console_refuses_stops_the_collector_with_the_queue_kept(self):
        rig = Rig(self, key="dak_" + "some-other-key")
        rig.ask(SID_A)
        with self.assertRaises(hosted_collector.Fatal):
            rig.run()
        self.assertEqual([q["s"] for q in rig.collector.queue], [SID_A])
        with open(os.path.join(rig.workdir, hosted_collector.STATE_FILE), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["queue"][0]["s"], SID_A)  # saved for the restart
        self.assertNotIn("dak_", rig.logbuf.getvalue().replace("key-scopes", ""))

    def test_the_players_route_may_not_be_open_to_the_key(self):
        rig = Rig(self)
        rig.fake.override["/api/players/search"] = (403, {"error": "no"})
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual((counts["built"], counts["waiting"]), (0, 1))
        self.assertIn("PlayersUnavailable", rig.logbuf.getvalue())

    def test_a_key_that_may_not_read_any_profile_is_said_plainly_and_nobody_is_called_missing(self):
        rig = Rig(self)
        rig.fake.override["/api/players/101"] = (403, {})
        rig.fake.override["/api/players/102"] = (403, {})
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual(counts["built"], 0)
        self.assertEqual(rig.rows(), [])

    def test_the_reader_has_one_door_a_get_on_an_api_path(self):
        rig = Rig(self)
        reader = hosted_collector.Reader(rig.fake.url, KEY, sleep=lambda s: None, pause=0)
        self.addCleanup(reader.close)
        for bad in ("http://127.0.0.1/api/x", "//127.0.0.1/api/x", "/api/../x", "/other", "api/x", "/api/x?y=1", "/api/x#y", "/api/ x", "/api/x\r\nHost: y", ""):
            with self.assertRaises(console_api.ConsoleError, msg=bad):
                reader.get(bad)
        self.assertEqual(rig.fake.requests, [])
        self.assertEqual(reader.get("/api/players/search", {"q": "Aaa"})[0], 200)
        self.assertEqual({m for m, _ in rig.fake.requests}, {"GET"})
        for name in ("post", "put", "delete", "patch", "request", "send"):
            self.assertFalse(hasattr(reader, name) and callable(getattr(reader, name)) and name in ("post", "put", "delete", "patch"), name)

    def test_the_one_route_that_makes_the_console_run_a_command_takes_only_a_plain_map_name(self):
        rig = Rig(self)
        reader = hosted_collector.Reader(rig.fake.url, KEY, sleep=lambda s: None, pause=0)
        self.addCleanup(reader.close)
        for bad in (None, {}, {"map": ""}, {"map": "a b"}, {"map": "x;y"}, {"map": "a" * 65}, {"map": "ok", "extra": "1"},
                    {"map": "ok", "ids": "2"}, {"map": 5}, {"map": "ok\n"}, {"map": "$(x)"}, {"map": "a&b"}):
            with self.assertRaises(console_api.ConsoleError, msg=repr(bad)):
                reader.get("/api/sietches/dimensions", bad)
        self.assertEqual(rig.fake.requests, [])

    def test_a_state_file_or_link_table_that_is_a_pipe_a_folder_or_huge_is_never_opened_blind(self):
        rig = Rig(self)
        rig.ask(SID_A)
        collector = rig.start()
        for path, limit in ((rig.state, hosted_collector.MAX_STATE_FILE), (rig.links, hosted_collector.MAX_LINK_FILE)):
            if os.path.lexists(path):
                os.remove(path)
            os.mkdir(path)  # a folder in the file's place
            with self.assertRaises(OSError):
                hosted_collector.plain_file(path, limit)
            os.rmdir(path)
        with open(rig.state, "wb") as f:
            f.write(b" " * (hosted_collector.MAX_STATE_FILE + 1))
        with self.assertRaises(hosted_collector.Unsafe):
            collector.portal_state()
        if hasattr(os, "mkfifo"):
            os.remove(rig.state)
            os.mkfifo(rig.state)
            started = time.time()
            with self.assertRaises(hosted_collector.Unsafe):
                collector.portal_state()
            self.assertLess(time.time() - started, 20)

    # -- one checked descriptor (#298): the file is opened once, never by a name that was checked a moment before --------------------

    @staticmethod
    def within(seconds, call, *pipes):
        """call() in a thread, which must end within `seconds` (a lost O_NONBLOCK would block the open of a pipe for good: the test then
        FAILS in `seconds` instead of stalling the run). The pipes are opened for writing at the end so that a blocked thread ends."""
        box = {}

        def run():
            try:
                box["value"] = call()
            except BaseException as e:  # carried to the caller
                box["error"] = e

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        thread.join(seconds)
        stuck = thread.is_alive()
        for pipe in pipes:
            try:
                os.close(os.open(pipe, os.O_WRONLY | os.O_NONBLOCK))
            except OSError:
                pass
        if stuck:
            raise AssertionError("blocked for more than %s seconds on a pipe" % seconds)
        if "error" in box:
            raise box["error"]
        return box.get("value")

    def test_read_plain_refuses_a_file_that_grew_past_the_cap_after_the_size_was_read_and_reads_a_file_of_exactly_the_cap(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        path = os.path.join(folder, "grown.json")
        with open(path, "wb") as f:
            f.write(b"x" * 11)
        real = os.fstat

        def small(fd):  # the size as it was before the file grew
            info = real(fd)
            return os.stat_result((info.st_mode, info.st_ino, info.st_dev, info.st_nlink, info.st_uid, info.st_gid, 0, int(info.st_atime), int(info.st_mtime), int(info.st_ctime)))

        with mock.patch.object(os, "fstat", small):
            with self.assertRaises(OSError):
                hosted_collector.read_plain(path, 10)  # 11 bytes behind a size of 0: refused, not cut to 10
            with open(path, "wb") as f:
                f.write(b"y" * 10)
            self.assertEqual(hosted_collector.read_plain(path, 10), b"y" * 10)  # exactly the cap reads back whole

    def test_read_plain_refuses_a_file_with_more_than_one_name(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        path, other = os.path.join(folder, "one.json"), os.path.join(folder, "two.json")
        with open(path, "wb") as f:
            f.write(b"{}")
        self.assertEqual(hosted_collector.read_plain(path, 10), b"{}")
        os.link(path, other)
        for name in (path, other):
            with self.assertRaises(OSError):
                hosted_collector.read_plain(name, 10)

    @unittest.skipUnless(hasattr(os, "symlink") and os.name == "posix", "needs links")
    def test_read_plain_without_o_nofollow_still_refuses_a_link_and_a_name_swapped_after_it_was_looked_at(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        plain, decoy, link = (os.path.join(folder, n) for n in ("plain.json", "decoy.json", "link.json"))
        for name in (plain, decoy):
            with open(name, "wb") as f:
                f.write(b"{}")
        os.symlink(plain, link)
        with mock.patch.object(hosted_collector, "NOFOLLOW", 0):  # the platform has no O_NOFOLLOW
            self.assertEqual(hosted_collector.read_plain(plain, 10), b"{}")
            with self.assertRaises(OSError):
                hosted_collector.read_plain(link, 10)  # lstat shows a link
            with self.pretend_checked(link, decoy), self.assertRaises(OSError):
                hosted_collector.read_plain(link, 10)  # lstat showed a plain file; the open went to another one
        with mock.patch.object(hosted_collector, "NOFOLLOW", 0), mock.patch.object(os, "open", side_effect=AssertionError("opened")):
            with self.assertRaises(OSError):
                hosted_collector.read_plain(link, 10)  # a link is refused before anything is opened

    def test_read_plain_opens_one_descriptor_and_refuses_a_link_a_pipe_a_folder_and_a_file_over_the_cap(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        plain = os.path.join(folder, "plain.json")
        with open(plain, "wb") as f:
            f.write(b'{"a": 1}')
        self.assertEqual(hosted_collector.read_plain(plain, 100), b'{"a": 1}')
        self.assertEqual(hosted_collector.read_plain_json(plain, 100), {"a": 1})
        with self.assertRaises(FileNotFoundError):
            hosted_collector.read_plain(os.path.join(folder, "missing.json"), 100)
        with self.assertRaises(OSError):
            hosted_collector.read_plain(plain, 7)  # one byte over the cap
        self.assertEqual(hosted_collector.read_plain(plain, 8), b'{"a": 1}')  # exactly the cap
        os.mkdir(os.path.join(folder, "dir.json"))
        with self.assertRaises(OSError):
            hosted_collector.read_plain(os.path.join(folder, "dir.json"), 100)
        if hasattr(os, "symlink") and os.name == "posix":
            link = os.path.join(folder, "link.json")
            os.symlink(plain, link)
            with self.assertRaises(OSError):
                hosted_collector.read_plain(link, 100)
        if hasattr(os, "mkfifo"):
            pipe = os.path.join(folder, "pipe.json")
            os.mkfifo(pipe)
            with self.assertRaises(OSError):
                self.within(20, lambda: hosted_collector.read_plain(pipe, 100), pipe)  # opened without blocking, then refused by fstat

    @staticmethod
    def pretend_checked(target, decoy):
        """lstat as it answered a moment BEFORE `target` was swapped for something else: for `target` it describes `decoy`, a plain file."""
        real = os.lstat
        return mock.patch.object(os, "lstat", lambda path, *a, **k: real(decoy if path == target else path, *a, **k))

    @unittest.skipUnless(hasattr(os, "symlink") and os.name == "posix", "needs links")
    def test_a_link_swapped_in_after_a_name_was_checked_is_not_followed_by_the_link_table_the_poorer_check_or_the_scrub(self):
        rig = Rig(self)
        collector = rig.start()
        outside = os.path.join(rig.work, "outside.json")
        decoy = os.path.join(rig.work, "decoy.json")
        with open(decoy, "w", encoding="utf-8") as f:
            f.write("{}")
        # the link table: a link to a well-formed table of another file
        with open(outside, "w", encoding="utf-8") as f:
            json.dump({"links": []}, f)
        if os.path.lexists(rig.links):
            os.remove(rig.links)
        os.symlink(outside, rig.links)
        with self.pretend_checked(rig.links, decoy), self.assertRaises(hosted_collector.Unsafe):
            collector.link_table()
        # the poorer check: a link to a file that shows everything, in place of the old dataset
        old = os.path.join(rig.work, "old.json")
        with open(outside, "w", encoding="utf-8") as f:
            json.dump({"player": {"overview": {"characterName": "A"}}}, f)
        os.symlink(outside, old)
        same = json.dumps({"player": {"overview": {"characterName": "A"}}})
        with self.pretend_checked(old, decoy):
            self.assertFalse(collector.no_poorer(same, old))
        copy = os.path.join(rig.work, "copy.json")  # the positive control: a plain copy of the same file is read and compared
        shutil.copyfile(outside, copy)
        self.assertTrue(collector.no_poorer(same, copy))
        # the scrub: a dataset name that is a link to a file with a position in it is neither read nor rewritten
        name = "0" * 32 + ".json"
        path = os.path.join(rig.datasets, name)
        with open(outside, "w", encoding="utf-8") as f:
            json.dump({"person": None, "mapEnabled": True, "player": {"overview": {"characterName": "A", "x": 1000.5, "y": -2000}}}, f)
        os.symlink(outside, path)
        with self.pretend_checked(path, decoy):
            self.assertEqual(collector.scrub_old_datasets(), 0)
        self.assertTrue(os.path.islink(path))  # still the link: nothing was written in its place
        with open(outside, encoding="utf-8") as f:
            self.assertIn('"x"', f.read())

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs pipes")
    def test_a_pipe_in_place_of_the_link_table_the_old_dataset_or_a_dataset_blocks_nothing(self):
        rig = Rig(self)
        collector = rig.start()
        if os.path.lexists(rig.links):
            os.remove(rig.links)
        os.mkfifo(rig.links)
        old = os.path.join(rig.work, "old.json")
        os.mkfifo(old)
        piped = os.path.join(rig.datasets, "1" * 32 + ".json")
        os.mkfifo(piped)
        plain = os.path.join(rig.work, "plain.json")  # the positive control: the same text in a plain file is read and compared
        with open(plain, "w", encoding="utf-8") as f:
            f.write('{"player": {"overview": {"characterName": "A"}}}')
        same = '{"player": {"overview": {"characterName": "A"}}}'

        def calls():
            with self.assertRaises(hosted_collector.Unsafe):
                collector.link_table()
            self.assertFalse(collector.no_poorer(same, old))
            self.assertEqual(collector.scrub_old_datasets(), 0)
            return collector.no_poorer(same, plain)

        self.assertTrue(self.within(20, calls, rig.links, old, piped))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs pipes")
    def test_a_pipe_in_place_of_the_portal_state_blocks_nothing_and_stops_the_build_instead(self):
        rig = Rig(self)
        collector = rig.start()
        os.remove(rig.state)
        os.mkfifo(rig.state)
        with self.assertRaises(hosted_collector.Unsafe):
            self.within(20, collector.portal_state, rig.state)  # opened without blocking, then refused: nothing is built without the state

    @unittest.skipUnless(hasattr(os, "symlink") and os.name == "posix", "needs links")
    def test_a_link_in_place_of_the_portal_state_is_not_followed_even_when_the_name_looked_plain_a_moment_before(self):
        rig = Rig(self)
        collector = rig.start()
        collector.portal_state()  # the positive control: the plain file is read
        outside = os.path.join(rig.work, "outside.json")
        shutil.move(rig.state, outside)
        os.symlink(outside, rig.state)
        with self.assertRaises(hosted_collector.Unsafe):
            collector.portal_state()
        with self.pretend_checked(rig.state, outside), self.assertRaises(hosted_collector.Unsafe):
            collector.portal_state()  # the name was looked at, and said 'plain file', before it became a link: the open itself refuses

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs pipes")
    def test_a_pipe_that_looked_like_a_plain_file_a_moment_before_blocks_nothing_in_the_portal_state_read(self):
        rig = Rig(self)
        collector = rig.start()
        decoy = os.path.join(rig.work, "decoy.json")
        shutil.copyfile(rig.state, decoy)
        os.remove(rig.state)
        os.mkfifo(rig.state)
        with self.pretend_checked(rig.state, decoy), self.assertRaises(hosted_collector.Unsafe):
            self.within(20, collector.portal_state, rig.state)

    def test_a_link_row_with_odd_types_does_not_crash_the_collector(self):
        rig = Rig(self)
        with open(rig.links, "w", encoding="utf-8") as f:
            json.dump({"links": [{"steam_id": ["x"], "dataset": {"a": 1}}, 7, None, "text"]}, f)
        rig.ask(SID_A)
        counts = rig.run()
        self.assertEqual(counts["built"], 1)
        self.assertNotIn("Unexpected", rig.logbuf.getvalue())

    def test_an_unforeseen_error_in_one_request_drops_that_request_and_the_run_goes_on_without_a_traceback(self):
        rig = Rig(self)
        rig.ask(SID_A, SID_B)
        collector = rig.start()
        real = collector.handle

        def handle(request, reader, room=None):
            if request["s"] == SID_A:
                raise ZeroDivisionError("odd console data")
            return real(request, reader, room)
        collector.handle = handle
        counts = rig.run()
        self.assertEqual((counts["built"], counts["dropped"]), (1, 1))
        self.assertIn("event=unbuildable err=Unexpected", rig.logbuf.getvalue())
        self.assertNotIn("Traceback", rig.logbuf.getvalue())
        self.assertNotIn("odd console data", rig.logbuf.getvalue())
        collector.handle = lambda request, reader, room=None: (_ for _ in ()).throw(ValueError("x"))
        rig.ask(SID_C)
        collector.queue.append({"s": SID_C, "t": int(rig.now)})
        collector.negative.clear()
        collector.run_once()  # the same, whatever the error: no exception leaves run_once

    def test_a_profile_that_gave_no_steam_id_is_read_again_after_a_short_time_not_a_day(self):
        rig = Rig(self)
        rig.ask(SID_C)
        rig.run()
        collector = rig.collector
        failed = {a for a, v in collector.profiles.items() if v[0] is None}
        collector.profiles["999"] = (None, rig.now)
        collector.listing["999"] = "Nobody"
        reads = len(rig.fake.requests)
        reader = hosted_collector.Reader(rig.fake.url, KEY, sleep=lambda s: None, pause=0)
        self.addCleanup(reader.close)
        rig.now += hosted_collector.PROFILE_FAIL_TTL - 5
        collector.read_profiles(reader)
        self.assertEqual(collector.profiles["999"][1], rig.now - (hosted_collector.PROFILE_FAIL_TTL - 5))  # still trusted
        rig.now += 10
        collector.read_profiles(reader)
        self.assertEqual(collector.profiles["999"][1], rig.now)  # read again
        self.assertGreater(len(rig.fake.requests), reads)
        del failed

    def test_the_search_path_for_age_never_includes_the_current_folder(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        name = "age.exe" if os.name == "nt" else "age"
        path = os.path.join(folder, name)
        with open(path, "wb") as f:
            f.write(b"#!/bin/sh\n")
        os.chmod(path, 0o755)
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(folder)
        with mock.patch.dict(os.environ, {"PATH": os.pathsep.join(["", ".", folder, os.curdir])}):
            with self.assertRaises(hosted_collector.StartError):
                hosted_collector.find_age()

    def test_leftover_temporary_files_of_a_killed_process_are_swept_when_old_and_only_those(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        old, new, other = (os.path.join(folder, n) for n in (".tmp-old", ".tmp-new", "keep.json"))
        for path in (old, new, other):
            with open(path, "wb") as f:
                f.write(b"x")
        past = time.time() - hosted_collector.STALE_TMP - 60
        os.utime(old, (past, past))
        os.utime(other, (past, past))
        hosted_collector.sweep_leftovers(folder)
        self.assertEqual(sorted(os.listdir(folder)), [".tmp-new", "keep.json"])

    def test_every_pass_sweeps_the_leftover_temporary_files_of_every_shared_folder_and_touches_no_live_file(self):
        rig = Rig(self)
        rig.start()  # the sweep at the start has run: what is planted now is for the pass to find
        folders = [rig.datasets, os.path.dirname(rig.links), rig.spool, os.path.dirname(rig.state), rig.workdir]
        old = rig.now - hosted_collector.STALE_TMP - 60
        for round_ in (1, 2):  # a leftover that arrives between two passes is swept at the next one
            leftovers, keep = [], []
            for n, folder in enumerate(folders):
                stale, future, live, ahead = (os.path.join(folder, ".tmp-%s%d%d" % (kind, round_, n)) for kind in ("stale", "future", "live", "ahead"))
                other = os.path.join(folder, "other%d%d.json" % (round_, n))
                for path in (stale, future, live, ahead, other):
                    with open(path, "wb") as f:
                        f.write(b'{"links": []}')
                os.utime(stale, (old, old))
                os.utime(other, (old, old))
                os.utime(future, (rig.now + 30 * 86400,) * 2)  # a time set far ahead (past a day) does not keep a file
                os.utime(ahead, (rig.now + 2 * 3600,) * 2)  # two hours ahead is a clock stepped back, not a leftover: a write under way stays
                leftovers += [stale, future]
                keep += [live, ahead, other]
            self.assertEqual(rig.run()["built"], 0)
            self.assertEqual([p for p in leftovers if os.path.lexists(p)], [])
            self.assertEqual([p for p in keep if not os.path.exists(p)], [])  # a fresh temporary file (a write under way) and every other name stay

    def test_a_pass_that_cannot_use_the_console_still_sweeps_first(self):
        rig = Rig(self)
        collector = rig.start()
        path = os.path.join(rig.datasets, ".tmp-killed")
        with open(path, "wb") as f:
            f.write(b"{}")
        old = rig.now - hosted_collector.STALE_TMP - 60
        os.utime(path, (old, old))
        collector.make_reader = lambda: (_ for _ in ()).throw(OSError("no console"))
        try:
            collector.run_once()
        except Exception:
            pass
        self.assertFalse(os.path.exists(path))

    @unittest.skipUnless(hasattr(os, "fchmod"), "needs file modes")
    def test_a_file_is_made_group_readable_only_when_it_is_complete(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        seen = []
        real = os.fchmod
        with mock.patch("os.fchmod", side_effect=lambda fd, mode: (seen.append(os.fstat(fd).st_size), real(fd, mode))[1]):
            hosted_pilot.atomic_write(os.path.join(folder, "x.json"), b"0123456789", 0o640)
        self.assertEqual(seen, [10])  # the data was all written before the mode was widened
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(folder, "x.json")).st_mode), 0o640)

    def test_the_source_has_no_way_to_send_any_other_method(self):
        with open(os.path.join(ROOT, "tools", "hosted_collector.py"), encoding="utf-8") as f:
            src = f.read()
        for banned in ('"POST"', "'POST'", '"PUT"', '"PATCH"', '"DELETE"', "urlopen", "urllib.request", ".post(", "requests.", "HTTPConnection(", "HTTPSConnection(",
                       "os.system", "shell=True", "os.environ["):
            self.assertNotIn(banned, src, banned)


class Starting(unittest.TestCase):
    def test_it_starts_with_the_key_in_memory_only_and_says_the_scopes_were_not_checked(self):
        rig = Rig(self)
        collector = rig.start()
        self.assertEqual(collector.key, KEY)
        self.assertIn("scopes were not checked for write access", rig.logbuf.getvalue())
        self.assertNotIn(KEY, rig.logbuf.getvalue())

    def test_a_key_with_trailing_white_space_is_cut_and_works(self):
        rig = Rig(self, key_text=KEY + "\r\n \n\t")
        self.assertEqual(rig.start().key, KEY)
        rig.ask(SID_A)
        self.assertEqual(rig.run()["built"], 1)

    def test_a_key_with_white_space_inside_is_refused_without_saying_what_it_was(self):
        rig = Rig(self, key_text="dak_test made-up")
        with self.assertRaises(hosted_collector.StartError) as caught:
            rig.start()
        self.assertNotIn("made-up", str(caught.exception))

    def test_an_empty_or_enormous_key_is_refused(self):
        for text in ("\n", "x" * 600):
            rig = Rig(self, key_text=text)
            with self.assertRaises(hosted_collector.StartError, msg=repr(text[:5])):
                rig.start()

    def test_a_missing_age_program_is_a_refusal_to_start(self):
        with mock.patch.object(hosted_collector.shutil, "which", return_value=None):
            with self.assertRaises(hosted_collector.StartError) as caught:
                hosted_collector.find_age()
        self.assertIn("age", str(caught.exception))
        rig = Rig(self)
        with mock.patch.object(hosted_collector.shutil, "which", return_value=None), \
                contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as code:
            hosted_collector.main(["--config", rig.config_path, "--key-file", rig.key_path, "--identity", rig.identity_path,
                                   "--datasets", rig.datasets, "--links", rig.links, "--state", rig.state, "--spool", rig.spool,
                                   "--workdir", rig.workdir, "--once"])
        self.assertEqual(code.exception.code, 2)
        self.assertIn("age program was not found", err.getvalue())
        self.assertNotIn(KEY, err.getvalue())

    def test_an_age_program_that_does_not_run_is_a_refusal(self):
        rig = Rig(self)
        with self.assertRaises(hosted_collector.StartError):
            hosted_collector.check_age([os.path.join(rig.work, "no-such-program")])
        with self.assertRaises(hosted_collector.StartError):
            hosted_collector.check_age([sys.executable, "-I", "-c", "import sys; sys.exit(3)"])

    def test_a_wrong_identity_is_a_refusal_that_says_nothing_about_the_key(self):
        rig = Rig(self, identity=OTHER_IDENTITY)
        os.chmod(rig.identity_path, 0o600)
        with open(rig.identity_path, "w", encoding="utf-8") as f:
            f.write("# a different identity\n" + OTHER_IDENTITY + "\n")
        os.chmod(rig.identity_path, 0o400)
        with self.assertRaises(hosted_collector.StartError) as caught:
            rig.start()
        self.assertIn("could not decrypt", str(caught.exception))
        self.assertNotIn(KEY, str(caught.exception))
        self.assertNotIn(KEY, rig.logbuf.getvalue())

    def test_a_file_that_is_not_an_age_file_is_a_refusal(self):
        rig = Rig(self)
        with open(rig.key_path, "wb") as f:
            f.write(KEY.encode() + b"\n")  # a plain key where the encrypted file belongs
        with self.assertRaises(hosted_collector.StartError) as caught:
            rig.start()
        self.assertNotIn(KEY, str(caught.exception))

    def test_a_missing_or_empty_key_file_or_identity_is_a_refusal(self):
        rig = Rig(self)
        os.remove(rig.key_path)
        with self.assertRaises(hosted_collector.StartError):
            rig.start()
        open(rig.key_path, "wb").close()
        with self.assertRaises(hosted_collector.StartError):
            rig.start()
        os.chmod(rig.identity_path, 0o600)
        os.remove(rig.identity_path)
        with self.assertRaises(hosted_collector.StartError):
            rig.start()

    def test_an_identity_others_can_read_is_a_refusal(self):
        if os.name == "nt":
            self.skipTest("file modes")
        rig = Rig(self)
        os.chmod(rig.identity_path, 0o644)
        with self.assertRaises(hosted_collector.StartError) as caught:
            rig.start()
        self.assertIn("0400", str(caught.exception))

    def test_the_identity_must_not_sit_beside_the_encrypted_key(self):
        rig = Rig(self)
        beside = os.path.join(os.path.dirname(rig.key_path), "collector.identity")
        shutil.copy(rig.identity_path, beside)
        os.chmod(beside, 0o400)
        rig.args.identity = beside
        with self.assertRaises(hosted_collector.StartError) as caught:
            rig.start()
        self.assertIn("different folders", str(caught.exception))

    def test_a_configuration_that_would_allow_another_method_is_refused(self):
        rig = Rig(self)
        for methods in (["GET", "POST"], ["POST"], "GET", ["get"], []):
            with open(rig.config_path, "w", encoding="utf-8") as f:
                json.dump({"url": rig.fake.url, "methods": methods}, f)
            with self.assertRaises(hosted_collector.StartError, msg=str(methods)) as caught:
                rig.start()
            self.assertIn("other than GET", str(caught.exception))
        with open(rig.config_path, "w", encoding="utf-8") as f:
            json.dump({"url": rig.fake.url, "methods": ["GET"]}, f)
        rig.start()  # exactly GET is fine

    def test_the_configuration_is_read_strictly(self):
        rig = Rig(self)
        for value in ({}, {"url": ""}, {"url": rig.fake.url, "key": "x"}, {"url": rig.fake.url, "pin": 3}, {"url": rig.fake.url, "allowHttp": "yes"},
                      {"url": "http://example.test"}, {"url": "ftp://x"}, [], "text"):
            with open(rig.config_path, "w", encoding="utf-8") as f:
                json.dump(value, f)
            with self.assertRaises(hosted_collector.StartError, msg=str(value)):
                rig.start()
        with open(rig.config_path, "w", encoding="utf-8") as f:
            f.write("{bad")
        with self.assertRaises(hosted_collector.StartError):
            rig.start()

    def test_it_will_not_start_without_the_portals_state_file_or_the_folders(self):
        rig = Rig(self)
        os.remove(rig.state)
        with self.assertRaises(hosted_collector.StartError):
            rig.start()
        rig.write_state({"revoked": []})
        shutil.rmtree(rig.spool)
        with self.assertRaises(hosted_collector.StartError):
            rig.start()

    def test_only_one_collector_uses_the_work_folder(self):
        if hosted_collector.fcntl is None:
            self.skipTest("no file locks here")
        rig = Rig(self)
        rig.start()
        with self.assertRaises(hosted_collector.StartError) as caught:
            hosted_collector.build_collector(rig.args, log=hosted_collector.Log(io.StringIO()), find=lambda: AGE)
        self.assertIn("another collector", str(caught.exception))

    def test_the_command_line_has_the_limits_and_refuses_nonsense(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            hosted_collector.main(["--config", "x", "--key-file", "x", "--identity", "x", "--datasets", "x", "--links", "x", "--state", "x",
                                   "--spool", "x", "--workdir", "x", "--max-builds", "0"])


class NoSecretLeft(unittest.TestCase):
    """The plain key appears nowhere: not in a log, a file, a state, a child process's arguments or its environment."""

    def test_the_key_is_in_no_output_no_file_no_argument_and_no_environment_of_the_child(self):
        rig = Rig(self)
        calls = []
        real = subprocess.run

        def spy(args, **kw):
            calls.append((list(args), dict(kw.get("env") or {})))
            return real(args, **kw)
        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.object(hosted_collector.subprocess, "run", spy), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            rig.ask(SID_A, SID_B)
            rig.run()
            rig.fake.override["/api/players/search"] = (500, {})
            rig.ask(SID_C)
            rig.run()
        self.assertTrue(calls)
        for args, env in calls:
            self.assertNotIn(KEY, " ".join(args))
            self.assertNotIn(KEY, " ".join(env.values()))
        for text in (stdout.getvalue(), stderr.getvalue()):
            self.assertNotIn(KEY, text)
        blob = rig.every_file_text()
        self.assertNotIn(KEY.encode(), blob)
        self.assertNotIn(KEY.encode("utf-16-le"), blob)
        self.assertNotIn(KEY.encode().hex().encode(), blob)
        self.assertNotIn(SID_A.encode(), rig.logbuf.getvalue().encode())
        self.assertNotIn(SID_B.encode(), rig.logbuf.getvalue().encode())

    def test_every_log_line_has_the_fixed_shape_and_no_id_name_or_path(self):
        rig = Rig(self)
        rig.ask(SID_A, SID_B, SID_C)
        rig.run()
        rig.now += 10 ** 5
        rig.run()
        lines = rig.logbuf.getvalue().splitlines()
        self.assertGreater(len(lines), 3)
        for text in lines:
            self.assertRegex(text, hosted_collector.Log.LINE.pattern)
            for word in ("Aaa", "Bbb", "Tester", "BaseAaa", rig.work, "127.0.0.1", "7656119"):
                self.assertNotIn(word, text)

    def test_a_value_that_is_not_a_plain_word_cannot_reach_the_log(self):
        buf = io.StringIO()
        hosted_collector.Log(buf).emit("x-test", err="has spaces and /paths", n=3)
        self.assertRegex(buf.getvalue(), r"err=x n=3\n$")

    def test_the_helper_never_writes_prints_or_passes_on_the_command_line_the_plain_key(self):
        work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, work, True)
        out = os.path.join(work, "console-key.age")
        recipient = fake_age.recipient_for("# made for the tests\n" + IDENTITY + "\n")
        calls = []
        real = subprocess.run

        def spy(args, **kw):
            calls.append(list(args))
            return real(args, **kw)
        stdout = io.StringIO()
        with mock.patch.dict(os.environ, {"TEST_COLLECTOR_KEY": KEY}), mock.patch.object(hosted_collector.subprocess, "run", spy), \
                mock.patch.object(encrypt_console_key.subprocess, "run", spy), contextlib.redirect_stdout(stdout):
            encrypt_console_key.main(["--key-env", "TEST_COLLECTOR_KEY", "--recipient", recipient, "--out", out], find=lambda: AGE)
        self.assertNotIn(KEY, stdout.getvalue())
        for args in calls:
            self.assertNotIn(KEY, " ".join(args))
        self.assertIn(recipient, calls[-1])  # the only thing on the command line is the public key
        with open(out, "rb") as f:
            data = f.read()
        self.assertNotIn(KEY.encode(), data)
        self.assertEqual(os.listdir(work), ["console-key.age"])


class KeyHelper(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.work, True)
        self.out = os.path.join(self.work, "console-key.age")
        self.recipient = fake_age.recipient_for("# made for the tests\n" + IDENTITY + "\n")
        patch = mock.patch.dict(os.environ, {"TEST_COLLECTOR_KEY": KEY})
        patch.start()
        self.addCleanup(patch.stop)

    def run_helper(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                encrypt_console_key.main(list(argv), find=lambda: AGE)
                code = 0
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_what_the_helper_makes_the_collector_can_read_with_its_identity_only(self):
        code, out, _ = self.run_helper("--key-env", "TEST_COLLECTOR_KEY", "--recipient", self.recipient, "--out", self.out)
        self.assertEqual(code, 0)
        self.assertNotIn(KEY, out)
        keys, ident = os.path.join(self.work, "keys"), os.path.join(self.work, "ident")
        os.mkdir(keys), os.mkdir(ident)
        shutil.move(self.out, os.path.join(keys, "k.age"))
        right, wrong = os.path.join(ident, "right"), os.path.join(ident, "wrong")
        for path, text in ((right, "# made for the tests\n" + IDENTITY + "\n"), (wrong, "# x\n" + OTHER_IDENTITY + "\n")):
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            os.chmod(path, 0o400)
        self.assertEqual(hosted_collector.decrypt_key(AGE, right, os.path.join(keys, "k.age")), KEY)
        with self.assertRaises(hosted_collector.StartError):
            hosted_collector.decrypt_key(AGE, wrong, os.path.join(keys, "k.age"))

    def test_the_recipient_may_come_from_a_file(self):
        path = os.path.join(self.work, "collector.pub")
        with open(path, "w", encoding="utf-8") as f:
            f.write(self.recipient + "\n")
        self.assertEqual(self.run_helper("--key-env", "TEST_COLLECTOR_KEY", "--recipient-file", path, "--out", self.out)[0], 0)

    def test_it_refuses_a_recipient_that_is_not_an_age_public_key_and_says_nothing_secret(self):
        for bad in ("", "age1short", "AGE-SECRET-KEY-" + "FAKE", "age1" + "b" * 58, self.recipient + "x", "-o /tmp/x"):
            code, out, err = self.run_helper("--key-env", "TEST_COLLECTOR_KEY", "--recipient", bad, "--out", self.out)
            self.assertNotEqual(code, 0, bad)
            self.assertNotIn(KEY, out + str(code) + err)
        self.assertFalse(os.path.exists(self.out))

    def test_it_does_not_overwrite_without_being_told(self):
        open(self.out, "w").close()
        code, _, _ = self.run_helper("--key-env", "TEST_COLLECTOR_KEY", "--recipient", self.recipient, "--out", self.out)
        self.assertIn("exists already", str(code))
        self.assertEqual(os.path.getsize(self.out), 0)
        self.assertEqual(self.run_helper("--key-env", "TEST_COLLECTOR_KEY", "--recipient", self.recipient, "--out", self.out, "--replace")[0], 0)
        self.assertGreater(os.path.getsize(self.out), 0)

    def test_a_missing_key_or_age_is_a_plain_error(self):
        code, _, _ = self.run_helper("--key-env", "NO_SUCH_VARIABLE_FOR_TESTS", "--recipient", self.recipient, "--out", self.out)
        self.assertIn("encrypt_console_key", str(code))
        self.assertFalse(os.path.exists(self.out))
        with contextlib.redirect_stderr(io.StringIO()), mock.patch.object(hosted_collector.shutil, "which", return_value=None), \
                self.assertRaises(SystemExit) as caught:
            encrypt_console_key.main(["--key-env", "TEST_COLLECTOR_KEY", "--recipient", self.recipient, "--out", self.out])
        self.assertIn("age program was not found", str(caught.exception.code))
        self.assertNotIn(KEY, str(caught.exception.code))


@needs(bool(shutil.which("age") and shutil.which("age-keygen")), "the real age program is not installed")
class RealAge(unittest.TestCase):
    """The same round trip with the real age program (CI installs it; REQUIRE_TOOL_TESTS makes a missing one a failure)."""

    def test_a_key_encrypted_by_the_helper_is_read_by_the_collector_through_real_age(self):
        work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, work, True)
        os.mkdir(os.path.join(work, "i"))
        os.mkdir(os.path.join(work, "k"))
        identity = os.path.join(work, "i", "id.txt")
        # age 1.4 and later make post-quantum keys (age1pq1...) unless told otherwise; the helper takes the classic shape,
        # and older age programs do not know the flag, so try it first and fall back to the plain call.
        made = subprocess.run(["age-keygen", "-pq=false", "-o", identity], capture_output=True, text=True)
        if made.returncode != 0:
            made = subprocess.run(["age-keygen", "-o", identity], capture_output=True, text=True)
        recipient = re.search(r"age1[a-z0-9]{58}", made.stdout + made.stderr).group(0)
        os.chmod(identity, 0o400)
        encrypted = os.path.join(work, "k", "key.age")
        with mock.patch.dict(os.environ, {"TEST_COLLECTOR_KEY": KEY}), contextlib.redirect_stdout(io.StringIO()):
            encrypt_console_key.main(["--key-env", "TEST_COLLECTOR_KEY", "--recipient", recipient, "--out", encrypted])
        self.assertEqual(hosted_collector.decrypt_key(hosted_collector.find_age(), identity, encrypted), KEY)


class ActionList(unittest.TestCase):
    """The key needs only the Read scopes of the collector's action list (issue 58 follow-up): the client refuses every other route
    before any request, and --check-key asks the console, with harmless GETs, whether the key has those scopes."""

    def test_every_route_a_full_build_uses_is_on_the_list_and_nothing_else_was_asked(self):
        rig = Rig(self)
        rig.ask(SID_A, SID_B)
        self.assertEqual(rig.run()["built"], 2)
        seen = {request[1].split("?")[0] for request in rig.fake.requests}
        self.assertGreater(len(seen), 15)
        for path in seen:
            self.assertIsNotNone(hosted_collector.scope_of(path), path)

    def test_a_route_that_is_not_on_the_list_is_refused_before_any_request(self):
        rig = Rig(self)
        reader = hosted_collector.Reader(rig.fake.url, KEY, sleep=lambda s: None, pause=0)
        self.addCleanup(reader.close)
        for path in ("/api/admin/users", "/api/admin/landsraad/reset", "/api/players/101/kick", "/api/players/101/currency/add",
                     "/api/players/abc", "/api/players/%s" % ("1" * 21), "/api/bases/5/delete", "/api/bases/x/water",
                     "/api/server/restart", "/api/server/logs", "/api/keys", "/api/settings", "/api/vehicles/5/teleport",
                     "/api/players/101/../../admin/users", "/api/", "/api", "/", "", None, 5, "/api/players/search/", "api/players/search",
                     "/api/players/101\n", "/api/exchange/buy", "/api/guilds/77/kick", "/api/sietches/dimensions/x"):
            with self.assertRaises(console_api.ConsoleError, msg=repr(path)):
                reader.get(path)
        self.assertEqual(rig.fake.requests, [])

    def test_the_list_names_only_read_scopes_and_each_route_has_one(self):
        self.assertEqual(hosted_collector.SCOPES, ("Bases", "Exchange", "Guilds", "Landsraad", "Players", "Server", "Sietches", "Vehicles"))
        self.assertEqual(hosted_collector.scope_of("/api/bases/5/containers/9"), "Bases")
        self.assertEqual(hosted_collector.scope_of("/api/players/101/solaris-coin"), "Players")
        self.assertEqual(hosted_collector.scope_of("/api/vehicles/7/storage"), "Vehicles")
        self.assertEqual(hosted_collector.scope_of("/api/sietches/dimensions"), "Sietches")

    def test_every_probe_is_on_the_list_with_the_scope_it_names(self):
        for scope, path, params, _ in hosted_collector.PROBES:
            self.assertEqual(hosted_collector.scope_of(path), scope, path)
        self.assertFalse([p for p in hosted_collector.PROBES if p[1] == "/api/sietches/dimensions"])  # the console runs a command for it

    def check(self, rig, **kw):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = hosted_collector.run_check_key(argparse.Namespace(config=rig.config_path, key_file=rig.key_path,
                                                                     identity=rig.identity_path, pause=0.0), find=lambda: AGE, **kw)
        return code, out.getvalue(), err.getvalue()

    def test_check_key_reports_each_scope_and_exits_0_when_none_is_refused(self):
        rig = Rig(self)
        rig.fake.title = "Example"
        code, out, err = self.check(rig)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(rig.fake.requests), len(hosted_collector.PROBES))
        self.assertTrue(all(request[0] == "GET" for request in rig.fake.requests))
        for scope in hosted_collector.SCOPES:
            self.assertIn(scope, out)
        self.assertNotIn("REFUSED", out)
        self.assertIn("cannot be tested with a GET", out)

    def test_check_key_names_the_scope_the_key_lacks_and_exits_1(self):
        rig = Rig(self)
        rig.fake.title = None  # the fake console refuses the server status route like a key without Read on Server
        code, out, _ = self.check(rig)
        self.assertEqual(code, 1)
        self.assertIn("REFUSED (no Read on Server)", out)
        self.assertEqual(out.count("REFUSED"), 1)

    def test_check_key_does_not_call_a_404_allowed_where_the_route_should_exist(self):
        rig = Rig(self)
        rig.fake.title = "Example"
        rig.fake.override["/api/server/status"] = (404, {})  # this client reads a 404 here as "the key may not read it"
        rig.fake.override["/api/players/0"] = (500, {})  # an id that does not exist: a real console answers 400 or 500
        rig.fake.override["/api/vehicles/0/storage"] = (400, {})
        rig.fake.override["/api/exchange/stats"] = (500, {})
        code, out, _ = self.check(rig)
        self.assertEqual(code, 1)
        self.assertIn("UNCLEAR (answer 404", out)
        self.assertIn("UNCLEAR (answer 500", out)
        self.assertEqual(out.count("UNCLEAR"), 2)
        self.assertNotIn("REFUSED", out)

    def test_check_key_with_a_key_the_console_refuses_stops_after_one_request_and_prints_no_key(self):
        rig = Rig(self, key="dak_" + "wrong-key-for-tests")
        code, out, err = self.check(rig)
        self.assertEqual(code, 1)
        self.assertIn("refused the key itself", out)
        self.assertEqual(len(rig.fake.requests), 1)
        for text in (out, err):
            self.assertNotIn("wrong-key-for-tests", text)

    def test_check_key_prints_neither_the_key_nor_the_console_address_nor_a_name(self):
        rig = Rig(self)
        rig.fake.title = "Example"
        code, out, err = self.check(rig)
        for text in (out, err):
            self.assertNotIn(KEY, text)
            self.assertNotIn(rig.fake.url, text)
            self.assertNotIn("Aaa", text)

    def test_check_key_needs_no_folders_and_cannot_start_without_age_or_with_a_bad_config(self):
        rig = Rig(self)
        with open(rig.config_path, "w", encoding="utf-8") as f:
            f.write("{}")
        code, out, err = self.check(rig)
        self.assertEqual(code, 2)
        self.assertIn("needs", err)
        self.assertEqual(rig.fake.requests, [])

    def test_the_command_line_runs_it_and_leaves_the_other_folders_optional(self):
        rig = Rig(self)
        rig.fake.title = "Example"
        out = io.StringIO()
        with mock.patch.object(hosted_collector, "find_age", return_value=AGE), contextlib.redirect_stdout(out):
            code = hosted_collector.main(["--config", rig.config_path, "--key-file", rig.key_path, "--identity", rig.identity_path,
                                          "--check-key", "--pause", "0"])
        self.assertEqual(code, 0)
        self.assertIn("allowed", out.getvalue())
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):  # without --check-key the folders are still required
            hosted_collector.main(["--config", rig.config_path, "--key-file", rig.key_path, "--identity", rig.identity_path])
        self.assertIn("--datasets is required", err.getvalue())

    def test_the_deployment_page_lists_every_scope_of_the_list_and_both_documents_name_the_check(self):
        for name in ("HOSTED-PORTAL-DEPLOYMENT.md", "HOSTED-PORTAL-THREAT-MODEL.md"):
            with open(os.path.join(ROOT, "docs", name), encoding="utf-8") as f:
                text = f.read()
            self.assertIn("--check-key", text, name)
            if name.startswith("HOSTED-PORTAL-DEPLOYMENT"):
                table = text[text.index("### 8.4a"):text.index("### 8.5")]
                for scope in hosted_collector.SCOPES:
                    self.assertIn("| %s |" % scope, table, scope)


class Deployment(unittest.TestCase):
    """The shipped unit file says what the deployment page says it does."""

    def unit(self):
        with open(os.path.join(ROOT, "deploy", "hosted-collector", "imperium-collector.service"), encoding="utf-8") as f:
            text = f.read().replace("\\\n", " ")
        settings = {}
        for raw in text.splitlines():
            if "=" in raw and not raw.lstrip().startswith("#"):
                name, _, value = raw.partition("=")
                settings.setdefault(name.strip(), []).append(value.strip())
        return text, settings

    def test_the_unit_is_locked_down(self):
        _, s = self.unit()
        for name, value in (("NoNewPrivileges", "yes"), ("ProtectSystem", "strict"), ("ProtectHome", "yes"), ("PrivateTmp", "yes"),
                            ("PrivateDevices", "yes"), ("Restart", "on-failure"), ("CapabilityBoundingSet", ""), ("ProtectKernelTunables", "yes"),
                            ("RestrictAddressFamilies", "AF_UNIX AF_INET AF_INET6"), ("IPAddressDeny", "any"), ("SystemCallArchitectures", "native")):
            self.assertEqual(s.get(name), [value], name)
        for name in ("MemoryMax", "TasksMax", "User", "Group", "ExecStart", "ReadWritePaths", "RestartSec"):
            self.assertIn(name, s, name)
        self.assertNotEqual(s["User"], ["root"])
        self.assertNotIn("--once", " ".join(s["ExecStart"]))  # the process loops itself; systemd only restarts it on failure
        self.assertEqual(sorted(s["IPAddressAllow"]), ["127.0.0.53", "192.0.2.10"])  # the console and the one resolver address (issue 233), nothing else

    def test_the_unit_may_write_only_the_folders_the_collector_needs_and_never_the_portals_state_file(self):
        text, s = self.unit()
        paths = " ".join(s["ReadWritePaths"]).split()
        self.assertEqual(len(paths), 4)  # datasets, link table folder, spool, its own state
        for path in paths:
            self.assertTrue(path.startswith("/var/lib/imperium"), path)
        self.assertNotIn("revoked", " ".join(paths))
        self.assertIn("ReadOnlyPaths", s)
        state = re.search(r"--state (\S+)", " ".join(s["ExecStart"])).group(1)
        for path in paths:
            self.assertFalse(state.startswith(path.rstrip("/") + "/"), path)  # the portal's state file is in none of the writable folders
        self.assertTrue(any(state.startswith(p.rstrip("/") + "/") for p in " ".join(s["ReadOnlyPaths"]).split()))

    def test_the_unit_holds_no_secret_and_no_address(self):
        text, _ = self.unit()
        for banned in ("dak_", "AGE-SECRET-KEY", "Environment=", "EnvironmentFile"):
            self.assertNotIn(banned, text)
        found = [a for a in re.findall(r"\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}", text) if a != "127.0.0.53"]  # the resolver stub is a loopback address, not a host fact
        self.assertEqual(found, ["192.0.2.10", "192.0.2.10"])  # the documentation address, twice


if __name__ == "__main__":
    unittest.main()
